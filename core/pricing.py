from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Q
from rest_framework.exceptions import ValidationError

from .constants import Category, RESOURCE_FIELDS, RESOURCE_LABELS
from .models import PriceRate, ResourceCapacity


CENT = Decimal("0.01")
MAX_COST = Decimal("9999999999999.99")
UNIT = {
    Category.EQUIPMENT: "шт.",
    Category.SOFTWARE: "лицензий",
    Category.VIRTUAL: "ВМ",
    Category.WAF: "сервисов",
    Category.LLM: "сотрудников",
    Category.NEURO: "лицензий",
}


def money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def quote(items, year, department):
    rates = {}

    def tariff(code, on_date):
        key = (code, on_date)
        if key not in rates:
            rates[key] = PriceRate.objects.filter(
                resource_type=code, currency="RUB", valid_from__lte=on_date,
                unit_price__gte=0,
            ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=on_date)).order_by(
                "-valid_from", "-pk",
            ).first()
        if rates[key] is None:
            label = RESOURCE_LABELS.get(code, Category(code).label if code in Category.values else code)
            raise ValidationError(f"В справочнике нет действующего тарифа «{label}» на {on_date:%d.%m.%Y}.")
        return rates[key]

    positions = []
    total = Decimal(0)
    for index, item in enumerate(items, start=1):
        category = item["category"]
        quantity = item["quantity"]
        on_date = item.get("start_date") or date(year, 1 + 3 * (item.get("purchase_quarter", 1) - 1), 1)
        rate = None
        current = 0
        breakdown = {}
        if category == Category.VIRTUAL:
            virtual = item["virtual_resource_details"]
            months = virtual["duration_months"]
            unit_price = Decimal(0)
            for code, field in RESOURCE_FIELDS.items():
                component_rate = tariff(code, on_date)
                multiplier = months if component_rate.billing_period == "month" else 1
                component = virtual[field] * component_rate.unit_price * multiplier
                unit_price += component
                breakdown[RESOURCE_LABELS[code]] = {
                    "price": str(component_rate.unit_price),
                    "period": component_rate.billing_period,
                    "subtotal": str(money(component * quantity)),
                }
        elif category == Category.LLM:
            rate = tariff(category, on_date)
            tokens = item["tokens_per_day"] * item["working_days"]
            unit_price = Decimal(tokens) * rate.unit_price / Decimal(1_000_000)
            breakdown["Токенов всего"] = str(int(quantity) * tokens)
            breakdown["Тариф за 1 млн токенов"] = str(rate.unit_price)
        else:
            if category == Category.WAF:
                current = department.current_waf_services
            elif category == Category.NEURO:
                current = department.current_neuro_users
            if quantity < current:
                raise ValidationError(
                    f"Позиция {index}. Укажите общую потребность с учётом текущего количества ({current})."
                )
            unit_price = item.get("unit_price")
            if category in (Category.WAF, Category.NEURO) or unit_price is None:
                rate = tariff(category, on_date)
                unit_price = rate.unit_price
            if category in (Category.WAF, Category.NEURO):
                breakdown["Текущее количество"] = str(current)
                breakdown["Дополнительно"] = str(int(quantity) - current)
        cost = money(quantity * unit_price)
        total += cost
        if total > MAX_COST:
            raise ValidationError("Итоговая сумма превышает допустимый предел.")
        positions.append({
            "estimated_total": cost,
            "estimated_unit_price": money(unit_price),
            "unit": UNIT[category],
            "price_rate": rate,
            "current_quantity": current,
            "cost_breakdown": breakdown,
        })
    return total, positions


def resource_needs(items):
    needs = defaultdict(lambda: {code: Decimal(0) for code in RESOURCE_FIELDS})
    for item in items:
        if item["category"] != Category.VIRTUAL:
            continue
        detail = item["virtual_resource_details"]
        pool_id = detail["resource_pool"].pk
        for code, field in RESOURCE_FIELDS.items():
            needs[pool_id][code] += detail[field] * item["quantity"]
    return needs


def availability(needs, capacities=None):
    if capacities is None:
        capacities = ResourceCapacity.objects.select_related("resource_pool").filter(
            resource_pool_id__in=needs, resource_type__in=RESOURCE_FIELDS,
        )
    rows = {(row.resource_pool_id, row.resource_type): row for row in capacities}
    report = []
    for pool_id, resources in needs.items():
        for code, amount in resources.items():
            row = rows.get((pool_id, code))
            free = max(Decimal(0), row.total_capacity - row.allocated_capacity) if row else Decimal(0)
            report.append({
                "pool": pool_id,
                "pool_name": row.resource_pool.pool_name if row else f"Пул №{pool_id}",
                "resource": RESOURCE_LABELS[code],
                "requested": str(amount),
                "available": str(free),
                "shortage": str(max(Decimal(0), amount - free)),
                "ok": amount <= free and bool(row and row.resource_pool.is_active),
            })
    return report


def assert_available(report):
    problems = [
        f"{row['pool_name']}, {row['resource']}: нужно {row['requested']}, свободно {row['available']}."
        for row in report if not row["ok"]
    ]
    if problems:
        raise ValidationError({"resources": ["Недостаточно доступных виртуальных ресурсов.", *problems]})
