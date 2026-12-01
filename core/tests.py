from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from .models import Request, ResourceAllocation, ResourceCapacity, ResourcePool, User


class PlanningTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", "--catalog-only", stdout=StringIO())
        cls.pool = ResourcePool.objects.get()
        cls.users = {user.email.split("@")[0]: user for user in User.objects.all()}

    def setUp(self):
        self.api = APIClient()
        self.list_url = reverse("request-list-create")
        self.quote_url = reverse("request-quote")

    def as_user(self, role):
        self.api.force_authenticate(self.users[role])

    def virtual(self, quantity=1, vcpu=150):
        return {
            "category": "virtual", "item_name": "ВМ", "quantity": quantity, "description": "Для проекта",
            "start_date": "2027-01-01", "end_date": "2027-02-28",
            "virtual_resource_details": {
                "resource_pool": self.pool.pk, "vcpu": vcpu, "ram_gb": 16, "hdd_gb": 4,
            },
        }

    def equipment(self):
        return {
            "category": "equipment", "item_name": "Монитор", "quantity": 3, "description": "Для сотрудников",
            "equipment_type": "Монитор", "is_domestic": True, "purchase_quarter": 1,
        }

    def payload(self, *items):
        return {"title": "План развития", "planning_year": 2027, "items": list(items)}

    def create(self, *items):
        self.as_user("employee")
        response = self.api.post(self.list_url, self.payload(*items), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["request_id"]

    def detail(self, pk):
        return self.api.get(reverse("request-detail", args=[pk]))

    def move(self, pk, role, action, expected=200, **details):
        self.as_user(role)
        response = self.api.post(
            reverse("request-transition", args=[pk]), {"action": action, **details}, format="json",
        )
        self.assertEqual(response.status_code, expected, response.data)
        return response.data

    def send_to_it(self, pk):
        self.move(pk, "employee", "submit")
        return self.move(pk, "manager", "to_it")

    def cpu_used(self):
        return ResourceCapacity.objects.get(resource_pool=self.pool, resource_type="vcpu").allocated_capacity

    def test_six_categories_match_reference_calculations(self):
        self.as_user("employee")
        response = self.api.post(self.quote_url, self.payload(
            self.equipment(), self.virtual(),
            {"category": "software", "item_name": "ПО", "quantity": 2, "description": "Для проекта",
             "is_domestic": True, "software_type": "Офисный пакет", "purchase_quarter": 1},
            {"category": "waf", "item_name": "Портал", "quantity": 27, "description": "22 + 5"},
            {"category": "neuro", "item_name": "Нейрошлюз", "quantity": 65, "description": "60 + 5"},
            {"category": "llm", "item_name": "Локальная LLM", "quantity": 6, "description": "Аналитика",
             "tokens_per_day": 2_000_000, "working_days": 22},
        ), format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([item["estimated_total"] for item in response.data["items"]],
                         ["45000.00", "4299.02", "10000.00", "27000.00", "97500.00", "26400.00"])
        self.assertEqual(response.data["total_cost"], "210199.02")
        self.assertTrue(all(row["ok"] for row in response.data["resources"]))
        self.assertEqual(Request.objects.count(), 0)

    def test_invalid_input_is_rejected_and_does_not_create_drafts(self):
        self.as_user("employee")
        for payload in [
            self.payload(),
            self.payload({**self.equipment(), "description": " "}),
            self.payload({**self.equipment(), "quantity": 0}),
            self.payload({**self.equipment(), "quantity": "1.5"}),
            self.payload({**self.equipment(), "unit_price": "-1"}),
            self.payload({**self.equipment(), "is_domestic": False}),
            self.payload({**self.virtual(), "end_date": "2026-01-01"}),
            self.payload({**self.virtual(), "end_date": "2027-02-31"}),
            self.payload({"category": "waf", "item_name": "Портал", "quantity": 2, "description": "Портал"}),
        ]:
            with self.subTest(payload=payload):
                response = self.api.post(self.list_url, payload, format="json")
                self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(Request.objects.count(), 0)

    def test_virtual_resources_allow_individual_zeros_but_require_positive_resource(self):
        self.as_user("employee")
        for values, expected in [
            ((0, 0, 100), 200), ((0, 16, 0), 200), ((2, 0, 0), 200),
            ((0, 0, 0), 400), ((-1, 0, 100), 400),
            ((0, -1, 100), 400), ((2, 0, -1), 400),
        ]:
            with self.subTest(values=values):
                item = self.virtual()
                item["virtual_resource_details"].update(zip(("vcpu", "ram_gb", "hdd_gb"), values))
                payload = self.payload(item)
                quote_response = self.api.post(self.quote_url, payload, format="json")
                self.assertEqual(quote_response.status_code, expected, quote_response.data)
                create_response = self.api.post(self.list_url, payload, format="json")
                self.assertEqual(create_response.status_code, 201 if expected == 200 else 400, create_response.data)

    def test_roles_scope_and_protected_fields(self):
        self.assertEqual(self.api.get(self.list_url).status_code, 403)
        self.as_user("employee")
        response = self.api.post(self.list_url, {
            **self.payload(self.equipment()), "status": "closed", "total_cost": "1",
            "author": self.users["employee2"].pk, "department": self.users["employee2"].department_id,
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        pk = response.data["request_id"]
        row = Request.objects.get(pk=pk)
        self.assertEqual(row.author, self.users["employee"])
        self.assertEqual(row.department_id, self.users["employee"].department_id)
        self.assertEqual(row.status.status_code, "draft")
        self.assertEqual(row.total_cost, Decimal("45000.00"))
        for role in ("employee2", "manager", "manager2", "it", "admin"):
            self.as_user(role)
            self.assertEqual(self.detail(pk).status_code, 404, role)
        self.move(pk, "employee", "submit")
        self.move(pk, "employee", "approve", expected=403)
        self.move(pk, "manager2", "to_it", expected=404)
        self.as_user("employee")
        update = self.api.patch(reverse("request-detail", args=[pk]), {"title": "Попытка"}, format="json")
        self.assertEqual(update.status_code, 403)
        self.as_user("manager")
        self.assertEqual(self.api.post(self.list_url, self.payload(self.equipment()), format="json").status_code, 403)

    def test_return_and_full_lifecycle_without_resource_owner_and_partial_execution(self):
        pk = self.create(self.virtual(quantity=2, vcpu=4))
        self.move(pk, "employee", "submit")
        self.move(pk, "manager", "return", expected=400, comment=" ")
        self.move(pk, "manager", "return", comment="Уточните назначение")
        self.as_user("employee")
        response = self.api.patch(reverse("request-detail", args=[pk]), {
            "title": "Сервер для отчётности", "items": [self.virtual(quantity=2, vcpu=4)],
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.send_to_it(pk)
        self.move(pk, "it", "return", comment="Добавьте описание нагрузки")
        self.send_to_it(pk)
        self.as_user("it")
        self.assertEqual(
            [action["code"] for action in self.detail(pk).data["actions"]],
            ["it_approve", "return"],
        )
        self.move(pk, "it", "to_owner", expected=403)
        self.move(pk, "it", "owner_approve", expected=403)
        self.move(pk, "it", "it_approve")
        self.move(pk, "manager", "approve")
        self.assertEqual(self.cpu_used(), 308)
        self.move(pk, "manager", "close", expected=403)
        progress = self.move(pk, "it", "start")
        item_id = progress["items"][0]["request_item_id"]
        self.move(pk, "it", "complete", expected=400, items=[{"request_item": item_id, "fulfilled_quantity": 3}])
        self.move(pk, "it", "complete", expected=400, items=[{"request_item": item_id, "fulfilled_quantity": 1}])
        self.move(pk, "it", "complete", comment="Вторая ВМ отложена", items=[
            {"request_item": item_id, "fulfilled_quantity": 1, "execution_comment": "Поднята первая ВМ"},
        ])
        result = self.move(pk, "manager", "close")
        self.assertEqual(result["status_code"], "closed")
        self.assertTrue(result["closed_at"])
        self.assertEqual(result["execution"]["items"][0]["quantity"], "1.00")
        self.assertEqual(result["execution"]["items"][0]["comment"], "Поднята первая ВМ")
        self.assertIn("Уточните назначение", [comment["text"] for comment in result["comments"]])
        self.assertEqual(len(result["history"]), 14)
        self.assertEqual(self.cpu_used(), 304)
        self.assertEqual(ResourceAllocation.objects.get().vcpu, 4)
        self.move(pk, "manager", "close", expected=403)

    def test_excess_and_second_approval_are_checked_atomically(self):
        shortage = self.create(self.virtual(quantity=2))
        result = self.send_to_it(shortage)
        self.assertEqual(result["resources"][0]["shortage"], "88.0000")
        self.move(shortage, "it", "it_approve", expected=400)
        self.move(shortage, "it", "return", comment="Нужно уменьшить vCPU")
        self.assertEqual(ResourceAllocation.objects.count(), 0)
        first = self.create(self.virtual())
        second = self.create(self.virtual())
        for pk in (first, second):
            self.send_to_it(pk)
            self.move(pk, "it", "it_approve")
        self.move(first, "manager", "approve")
        self.move(second, "manager", "approve", expected=400)
        self.assertEqual(self.cpu_used(), 450)
        self.assertEqual(ResourceAllocation.objects.count(), 1)
        self.assertEqual(Request.objects.get(pk=second).status.status_code, "final_review")

    def test_rejection_requires_comment_and_is_final(self):
        pk = self.create(self.equipment())
        self.move(pk, "employee", "submit")
        self.move(pk, "manager", "reject", expected=400)
        rejected = self.move(pk, "manager", "reject", comment="Дублирует закупку")
        self.assertEqual(rejected["status_code"], "rejected")
        self.assertFalse(rejected["actions"])
        self.move(pk, "employee", "submit", expected=403)

    def test_login_workspace_admin_and_idempotent_demo(self):
        for _ in range(2):
            call_command("seed_demo", stdout=StringIO())
        self.assertEqual(Request.objects.count(), 4)
        self.assertRedirects(self.client.get("/"), "/login/?next=/")
        self.assertEqual(self.client.get("/login/").status_code, 200)
        self.client.force_login(self.users["employee"])
        self.assertContains(self.client.get("/requests/new/"), "planning.js")
        self.assertRedirects(self.client.get("/admin/"), "/admin/login/?next=/admin/", fetch_redirect_response=False)
        self.client.force_login(self.users["admin"])
        self.assertEqual(self.client.get("/admin/core/user/add/").status_code, 200)
