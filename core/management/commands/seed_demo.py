from datetime import date

from django.core.management.base import BaseCommand
from django.db import transaction

from core.constants import RoleCode
from core.models import Department, PriceRate, Request, ResourceCapacity, ResourceOwner, ResourcePool, Role, User
from core.workflow import item_objects, save_request, transition


DEMO_PASSWORD = "Planning2027-demo!"


class Command(BaseCommand):
    help = "Заполнить справочники, демонстрационные учётные записи и заявки."

    def add_arguments(self, parser):
        parser.add_argument("--catalog-only", action="store_true", help="Без демонстрационных заявок.")
        parser.add_argument("--password", default=DEMO_PASSWORD, help="Пароль для создаваемых демо-аккаунтов.")

    @transaction.atomic
    def handle(self, *args, **options):
        analytics, _ = Department.objects.get_or_create(
            department_code="DEMO-AN", defaults={
                "department_name": "Аналитика", "current_waf_services": 22, "current_neuro_users": 60,
            },
        )
        operations, _ = Department.objects.get_or_create(
            department_code="DEMO-OPS", defaults={"department_name": "Операционная поддержка"},
        )
        it_department, _ = Department.objects.get_or_create(
            department_code="DEMO-IT", defaults={"department_name": "ИТ-служба"},
        )
        accounts = (
            ("employee", "Анна Смирнова", analytics, RoleCode.EMPLOYEE),
            ("manager", "Мария Соколова", analytics, RoleCode.MANAGER),
            ("it", "Анастасия Волкова", it_department, RoleCode.IT),
            ("owner", "Елена Орлова", it_department, RoleCode.IT),
            ("admin", "Яна Кузнецова", it_department, RoleCode.ADMIN),
            ("employee2", "Иван Морозов", operations, RoleCode.EMPLOYEE),
            ("manager2", "Ольга Васильева", operations, RoleCode.MANAGER),
        )
        users = {}
        for login, name, department, role in accounts:
            email = f"{login}@demo.test"
            user = User.objects.filter(email=email).first()
            if user is None:
                creator = User.objects.create_superuser if role == RoleCode.ADMIN else User.objects.create_user
                user = creator(email, name, options["password"], department=department, position=role.label)
            user.roles.add(Role.objects.get(role_name=role))
            users[login] = user

        pool, _ = ResourcePool.objects.get_or_create(pool_name="Основной ЦОД · демо")
        ResourceOwner.objects.get_or_create(user=users["owner"], resource_pool=pool, resource_type="virtual")
        for code, total, used, unit in (("vcpu", 512, 300, "шт."), ("ram", 1024, 600, "ГБ"), ("hdd", 6000, 4000, "ГБ")):
            ResourceCapacity.objects.get_or_create(resource_pool=pool, resource_type=code, defaults={
                "total_capacity": total, "allocated_capacity": used, "unit": unit,
            })
        for code, price, period in (
            ("equipment", "15000", "one_time"), ("software", "5000", "year"),
            ("vcpu", "15.342", "project"), ("ram", "119.131", "project"), ("hdd", "22.905", "project"),
            ("waf", "1000", "year"), ("neuro", "1500", "year"), ("llm", "100", "million_tokens"),
        ):
            PriceRate.objects.get_or_create(
                resource_type=code, currency="RUB", valid_from=date(2027, 1, 1),
                defaults={"unit_price": price, "billing_period": period},
            )

        if not options["catalog_only"]:
            self.seed_requests(users, pool)
        self.stdout.write(self.style.SUCCESS("Демонстрационные данные готовы."))

    def seed_requests(self, users, pool):
        employee = users["employee"]
        manager = users["manager"]
        it = users["it"]
        equipment = {
            "category": "equipment", "item_name": "Монитор 24″", "quantity": 3,
            "description": "Для рабочих мест команды аналитики.",
            "equipment_type": "Монитор", "purchase_quarter": 1, "is_domestic": True,
        }

        def virtual(vcpu, ram, hdd):
            return {
                "category": "virtual", "item_name": "ВМ для аналитики", "quantity": 1,
                "description": "Для обработки отчётов подразделения.",
                "start_date": "2027-01-01", "end_date": "2027-03-31",
                "virtual_resource_details": {
                    "resource_pool": pool.pk, "vcpu": vcpu, "ram_gb": ram, "hdd_gb": hdd,
                },
            }

        def create(number, title, items):
            if Request.objects.filter(request_number=number).exists():
                return None
            row = save_request(employee, {"title": title, "planning_year": 2027, "items": items})
            row.request_number = number
            row.save(update_fields=["request_number"])
            return row

        create("ДЕМО-2027-001", "Рабочие места и лицензии", [
            equipment,
            {"category": "software", "item_name": "Офисный пакет", "quantity": 2,
             "description": "Оформление отчётов.", "software_type": "Офисное ПО", "purchase_quarter": 2,
             "is_domestic": True},
            {"category": "waf", "item_name": "Портал аналитики", "quantity": 27,
             "description": "Защита 22 текущих и 5 новых сервисов."},
            {"category": "neuro", "item_name": "Нейрошлюз", "quantity": 65,
             "description": "60 текущих пользователей и 5 новых."},
            {"category": "llm", "item_name": "Локальная модель для аналитики", "quantity": 6,
             "description": "Обработка внутренних отчётов.", "tokens_per_day": 2_000_000, "working_days": 22},
        ])
        shortage = create("ДЕМО-2027-002", "Виртуальные мощности сверх остатка", [virtual(220, 500, 3000)])
        if shortage:
            transition(shortage, employee, {"action": "submit"})
            transition(shortage, manager, {"action": "to_it"})
        ready = create("ДЕМО-2027-003", "ВМ для отчётности", [virtual(150, 16, 4)])
        if ready:
            transition(ready, employee, {"action": "submit"})
        closed = create("ДЕМО-2027-004", "Оснащение отдела · завершённая заявка", [equipment])
        if closed:
            for actor, action in (
                (employee, "submit"), (manager, "to_it"), (it, "it_approve"),
                (manager, "approve"), (it, "start"),
            ):
                transition(closed, actor, {"action": action})
            transition(closed, it, {
                "action": "complete", "comment": "Мониторы переданы в подразделение.",
                "items": [{"request_item": item.pk, "fulfilled_quantity": item.quantity} for item in item_objects(closed)],
            })
            transition(closed, manager, {"action": "close"})
