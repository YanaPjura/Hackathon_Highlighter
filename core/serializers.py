from decimal import Decimal

from rest_framework import serializers

from .constants import Category
from .models import Request, ResourcePool


def amount(minimum=0, **kwargs):
    return serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal(minimum), **kwargs,
    )


class VirtualInput(serializers.Serializer):
    resource_pool = serializers.PrimaryKeyRelatedField(queryset=ResourcePool.objects.filter(is_active=True))
    vcpu = amount()
    ram_gb = amount()
    hdd_gb = amount()

    def validate(self, attrs):
        if not any(attrs[field] > 0 for field in ("vcpu", "ram_gb", "hdd_gb")):
            raise serializers.ValidationError(
                "Хотя бы одно из полей vCPU, RAM или HDD должно быть больше нуля."
            )
        return attrs


class ItemInput(serializers.Serializer):
    category = serializers.ChoiceField(choices=Category.choices)
    item_name = serializers.CharField(max_length=200)
    quantity = serializers.IntegerField(min_value=1, max_value=9_999_999_999)
    description = serializers.CharField(max_length=4000)
    unit_price = serializers.DecimalField(
        max_digits=15, decimal_places=2, min_value=Decimal(0), required=False, allow_null=True,
    )
    recipients = serializers.CharField(max_length=500, allow_blank=True, required=False)
    purchase_quarter = serializers.IntegerField(min_value=1, max_value=4, required=False)
    is_domestic = serializers.BooleanField(required=False)
    equipment_type = serializers.CharField(max_length=100, required=False)
    manufacturer = serializers.CharField(max_length=100, required=False, allow_blank=True)
    model = serializers.CharField(max_length=150, required=False, allow_blank=True)
    specifications = serializers.CharField(max_length=4000, required=False, allow_blank=True)
    software_type = serializers.CharField(max_length=100, required=False)
    license_type = serializers.CharField(max_length=100, required=False, allow_blank=True)
    license_term = serializers.CharField(max_length=50, required=False, allow_blank=True)
    start_date = serializers.DateField(required=False)
    end_date = serializers.DateField(required=False)
    virtual_resource_details = VirtualInput(required=False)
    tokens_per_day = serializers.IntegerField(min_value=1, max_value=10**12, required=False)
    working_days = serializers.IntegerField(min_value=1, max_value=366, required=False)
    expected_savings = serializers.CharField(max_length=500, allow_blank=True, required=False)

    def validate(self, data):
        category = data["category"]
        common = ("category", "item_name", "quantity", "description")
        fields = {
            Category.EQUIPMENT: ("unit_price", "recipients", "purchase_quarter", "is_domestic",
                                 "equipment_type", "manufacturer", "model", "specifications"),
            Category.SOFTWARE: ("unit_price", "recipients", "purchase_quarter", "is_domestic",
                                "software_type", "license_type", "license_term"),
            Category.VIRTUAL: ("start_date", "end_date", "virtual_resource_details"),
            Category.WAF: (),
            Category.LLM: ("tokens_per_day", "working_days", "expected_savings"),
            Category.NEURO: (),
        }
        mandatory = {
            Category.EQUIPMENT: ("purchase_quarter", "equipment_type"),
            Category.SOFTWARE: ("purchase_quarter", "software_type"),
            Category.VIRTUAL: ("start_date", "end_date", "virtual_resource_details"),
            Category.LLM: ("tokens_per_day", "working_days"),
        }
        missing = {key: "Заполните обязательное поле." for key in mandatory.get(category, ()) if key not in data}
        if category in (Category.EQUIPMENT, Category.SOFTWARE) and not data.get("is_domestic"):
            missing["is_domestic"] = "Подтвердите, что позиция включена в отечественный реестр."
        if missing:
            raise serializers.ValidationError(missing)
        if category == Category.VIRTUAL:
            start, end = data["start_date"], data["end_date"]
            if end < start:
                raise serializers.ValidationError({"end_date": "Дата окончания должна быть не раньше даты начала."})
            data["virtual_resource_details"]["duration_months"] = (
                (end.year - start.year) * 12 + end.month - start.month + 1
            )
        return {key: data[key] for key in (*common, *fields[category]) if key in data}


class RequestInput(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True, max_length=4000)
    planning_year = serializers.IntegerField(min_value=2000, max_value=2100)
    items = ItemInput(many=True, allow_empty=False, max_length=100)

    def validate(self, data):
        items = data["items"]
        for category in (Category.WAF, Category.NEURO):
            if sum(item["category"] == category for item in items) > 1:
                raise serializers.ValidationError({"items": f"Объедините общую потребность «{category.label}» в одну позицию."})
        for i, item in enumerate(items, start=1):
            if item.get("start_date") and item["start_date"].year != data["planning_year"]:
                raise serializers.ValidationError({"items": f"Позиция {i}. Дата начала должна быть в году планирования."})
        return data


class FulfillmentInput(serializers.Serializer):
    request_item = serializers.IntegerField(min_value=1)
    fulfilled_quantity = amount()
    execution_comment = serializers.CharField(max_length=4000, required=False, allow_blank=True)


class TransitionInput(serializers.Serializer):
    action = serializers.CharField(max_length=30)
    comment = serializers.CharField(max_length=4000, required=False, allow_blank=True)
    items = FulfillmentInput(many=True, required=False, max_length=100)


class RequestSummary(serializers.ModelSerializer):
    author_name = serializers.CharField(source="author.full_name")
    department_name = serializers.CharField(source="department.department_name")
    status_code = serializers.CharField(source="status.status_code")
    status_name = serializers.CharField(source="status.status_name")

    class Meta:
        model = Request
        fields = (
            "request_id", "request_number", "title", "planning_year", "description", "author_name",
            "department_name", "status_code", "status_name", "total_cost", "created_at", "updated_at",
            "submitted_at", "closed_at",
        )


def item_input(item):
    result = {
        "category": item.category, "item_name": item.item_name, "quantity": int(item.quantity),
        "description": item.description,
    }
    if item.category in (Category.EQUIPMENT, Category.SOFTWARE):
        result.update(
            recipients=item.recipients, purchase_quarter=item.purchase_quarter,
            unit_price=str(item.estimated_unit_price) if item.price_rate_id is None and item.estimated_unit_price is not None else None,
        )
        if item.category == Category.EQUIPMENT and hasattr(item, "equipment_details"):
            detail = item.equipment_details
            result.update(equipment_type=detail.equipment_type, manufacturer=detail.manufacturer,
                          model=detail.model, specifications=detail.specifications, is_domestic=detail.is_domestic)
        if item.category == Category.SOFTWARE and hasattr(item, "software_details"):
            detail = item.software_details
            result.update(software_type=detail.software_type, license_type=detail.license_type,
                          license_term=detail.license_term, is_domestic=detail.is_domestic)
    if item.category == Category.VIRTUAL and hasattr(item, "virtual_resource_details"):
        detail = item.virtual_resource_details
        result.update(start_date=item.start_date, end_date=item.end_date, virtual_resource_details={
            "vcpu": str(detail.vcpu), "ram_gb": str(detail.ram_gb), "hdd_gb": str(detail.hdd_gb),
            "resource_pool": detail.resource_pool_id,
        })
    if item.category == Category.LLM:
        result.update(tokens_per_day=item.tokens_per_day, working_days=item.working_days,
                      expected_savings=item.expected_savings)
    return result
