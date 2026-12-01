from collections import Counter
from collections.abc import Mapping
from decimal import Decimal
from uuid import uuid4

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from .constants import Category, EDITABLE, RESOURCE_FIELDS, RoleCode, Status
from .models import (
    Approval, EquipmentDetails, Execution, ExecutionItem, Request, RequestComment,
    RequestItem, RequestStatus, ResourceAllocation, ResourceCapacity, ResourceOwner,
    SoftwareDetails, StatusHistory, User, VirtualResourceDetails,
)
from .pricing import assert_available, availability, quote, resource_needs
from .serializers import RequestInput, item_input


ACTIONS = {
    "submit": "Отправить руководителю",
    "to_it": "Согласовать и передать в ИТ",
    "return": "Вернуть на доработку",
    "to_owner": "Передать владельцу ресурса",
    "it_approve": "Согласовать в ИТ",
    "owner_approve": "Согласовать от владельца",
    "approve": "Утвердить заявку",
    "reject": "Отклонить заявку",
    "start": "Начать исполнение",
    "complete": "Зафиксировать исполнение",
    "close": "Закрыть заявку",
}

ITEM_FIELDS = (
    "category", "item_name", "quantity", "description", "recipients", "purchase_quarter",
    "start_date", "end_date", "tokens_per_day", "working_days", "expected_savings",
)

DETAILS = {
    Category.EQUIPMENT: (EquipmentDetails, ("equipment_type", "manufacturer", "model", "specifications", "is_domestic")),
    Category.SOFTWARE: (SoftwareDetails, ("software_type", "license_type", "license_term", "is_domestic")),
}


def user_roles(user):
    if not hasattr(user, "_planning_roles"):
        user._planning_roles = set(user.roles.values_list("role_name", flat=True))
    return user._planning_roles


def visible_requests(user):
    roles = user_roles(user)
    visibility = Q(approvals__approver=user, approvals__decision__in=("owner_pending", "owner_approve", "owner_return"))
    if RoleCode.EMPLOYEE in roles:
        visibility |= Q(author=user)
    if RoleCode.MANAGER in roles:
        visibility |= Q(department_id=user.department_id) & ~Q(status__status_code=Status.DRAFT)
    if RoleCode.IT in roles:
        visibility |= Q(approvals__decision="to_it")
    return Request.objects.filter(visibility).distinct().select_related("status", "author", "department", "manager")


def editable(request, user):
    return (
        RoleCode.EMPLOYEE in user_roles(user)
        and request.author_id == user.pk
        and request.status.status_code in EDITABLE
    )


def ensure_employee(user):
    if RoleCode.EMPLOYEE not in user_roles(user):
        raise PermissionDenied("Создавать и рассчитывать заявки может сотрудник.")


def route_owners(request):
    pool_ids = set(VirtualResourceDetails.objects.filter(
        request_item__request=request,
    ).values_list("resource_pool_id", flat=True))
    owners_by_pool = {}
    for owner in ResourceOwner.objects.filter(
        resource_pool_id__in=pool_ids, resource_type=Category.VIRTUAL, is_active=True,
        user__is_active=True,
    ).exclude(user_id=request.author_id).order_by("pk"):
        owners_by_pool.setdefault(owner.resource_pool_id, owner.user_id)
    return set(owners_by_pool.values())


def pending_owner(request, user):
    return request.approvals.filter(approver=user, decision="owner_pending").first()


def available_actions(request, user):
    state = request.status.status_code
    roles = user_roles(user)
    if editable(request, user):
        return ["submit"]
    if state == Status.OWNER and pending_owner(request, user):
        return ["owner_approve", "return"]
    if RoleCode.MANAGER in roles and request.department_id == user.department_id and request.author_id != user.pk:
        if state == Status.MANAGER:
            return ["to_it", "return", "reject"]
        if state == Status.FINAL:
            return ["approve", "return", "reject"]
        if state == Status.EXECUTED:
            return ["close"]
    if RoleCode.IT in roles:
        if state == Status.IT:
            actions = ["it_approve", "return"]
            if route_owners(request) - {user.pk}:
                actions.insert(1, "to_owner")
            return actions
        if state == Status.APPROVED:
            return ["start"]
        if state == Status.IN_PROGRESS:
            return ["complete"]
    return []


def item_objects(request):
    return request.items.select_related(
        "equipment_details", "software_details", "virtual_resource_details__resource_pool",
    ).order_by("pk")


def input_from_request(request):
    return {
        "title": request.title, "description": request.description, "planning_year": request.planning_year,
        "items": [item_input(item) for item in item_objects(request)],
    }


def validated_request(data):
    serializer = RequestInput(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def get_status(code):
    return RequestStatus.objects.get(status_code=code)


def save_prices(request, items, positions, *, replace):
    existing = [] if replace else list(item_objects(request))
    if replace:
        request.items.all().delete()
    for index, (item, prices) in enumerate(zip(items, positions)):
        if not replace:
            RequestItem.objects.filter(pk=existing[index].pk).update(**prices)
            continue
        row = RequestItem.objects.create(
            request=request, **prices, **{key: item[key] for key in ITEM_FIELDS if key in item},
        )
        if row.category in DETAILS:
            model, fields = DETAILS[row.category]
            detail = {key: item[key] for key in fields if key in item}
            names = {"software_name": row.item_name} if row.category == Category.SOFTWARE else {}
            model.objects.create(request_item=row, justification=row.description, **detail, **names)
        if row.category == Category.VIRTUAL:
            VirtualResourceDetails.objects.create(request_item=row, **item["virtual_resource_details"])


def record_history(request, user, old_status, comment=""):
    StatusHistory.objects.create(
        request=request, old_status=old_status, new_status=request.status, user=user, comment=comment,
    )


@transaction.atomic
def save_request(user, data, request=None, *, partial=False):
    ensure_employee(user)
    previous = None
    if request is not None:
        request = Request.objects.select_for_update().select_related("author", "department", "status").get(pk=request.pk)
        if not editable(request, user):
            raise PermissionDenied("Редактировать может автор черновика или заявки на доработке.")
        previous = request.status
        # A partial update still validates the resulting complete document.
        if partial and isinstance(data, Mapping):
            data = {**input_from_request(request), **{key: data[key] for key in data}}
    data = validated_request(data)
    department = request.department if request else user.department
    total, positions = quote(data["items"], data["planning_year"], department)
    fields = {key: data.get(key, "") for key in ("title", "description", "planning_year")}
    if request is None:
        manager = User.objects.filter(
            department=department, is_active=True, roles__role_name=RoleCode.MANAGER,
        ).exclude(pk=user.pk).order_by("pk").first()
        if manager is None:
            raise ValidationError("Для подразделения не назначен руководитель. Обратитесь к администратору.")
        request = Request.objects.create(
            request_number=f"ИТ-{data['planning_year']}-{uuid4().hex[:12].upper()}",
            author=user, department=department, manager=manager, status=get_status(Status.DRAFT),
            total_cost=total, **fields,
        )
    else:
        for key, value in fields.items():
            setattr(request, key, value)
        request.total_cost = total
        request.save(update_fields=[*fields, "total_cost", "updated_at"])
    save_prices(request, data["items"], positions, replace=True)
    record_history(request, user, previous, "Состав заявки обновлён." if previous else "Черновик создан.")
    return request


def capacity_inputs(request):
    items = []
    for row in item_objects(request):
        if row.category == Category.VIRTUAL:
            detail = getattr(row, "virtual_resource_details", None)
            if detail is None or detail.resource_pool_id is None:
                raise ValidationError("Для виртуальной позиции укажите пул ресурсов.")
            items.append({
                "category": row.category, "quantity": row.quantity,
                "virtual_resource_details": {
                    "resource_pool": detail.resource_pool,
                    **{field: getattr(detail, field) for field in RESOURCE_FIELDS.values()},
                },
            })
    return items


def locked_capacities(needs):
    return list(ResourceCapacity.objects.select_for_update().filter(
        resource_pool_id__in=needs, resource_type__in=RESOURCE_FIELDS,
    ).select_related("resource_pool").order_by("pk"))


def adjust_capacities(capacities, changes):
    for row in capacities:
        row.allocated_capacity += changes[row.resource_pool_id][row.resource_type]
    ResourceCapacity.objects.bulk_update(capacities, ["allocated_capacity"])


def reserve(request, now):
    needs = resource_needs(capacity_inputs(request))
    capacities = locked_capacities(needs)
    assert_available(availability(needs, capacities))
    adjust_capacities(capacities, needs)
    allocations = []
    for row in item_objects(request):
        if row.category == Category.VIRTUAL:
            detail = row.virtual_resource_details
            allocations.append(ResourceAllocation(
                request_item=row, resource_pool=detail.resource_pool, allocation_status="reserved",
                allocated_at=now,
                **{field: getattr(detail, field) * row.quantity for field in RESOURCE_FIELDS.values()},
            ))
    ResourceAllocation.objects.bulk_create(allocations)


def complete_execution(request, user, data, now):
    rows = {item.pk: item for item in item_objects(request)}
    submitted = data.get("items", [])
    if Counter(entry["request_item"] for entry in submitted) != Counter(list(rows)):
        raise ValidationError("Укажите фактическое количество по каждой позиции ровно один раз.")
    execution = request.execution
    results = []
    actual = {}
    for entry in submitted:
        row = rows[entry["request_item"]]
        quantity = entry["fulfilled_quantity"]
        if quantity > row.quantity or quantity % 1:
            raise ValidationError(f"«{row.item_name}»: укажите целое число от 0 до {row.quantity:.0f}.")
        actual[row.pk] = quantity
        results.append(ExecutionItem(
            execution=execution, request_item=row, fulfilled_quantity=quantity,
            execution_comment=entry.get("execution_comment", ""),
        ))
    if any(actual[pk] < row.quantity for pk, row in rows.items()) and not data.get("comment"):
        raise ValidationError("Поясните причину неполного исполнения в комментарии.")
    ExecutionItem.objects.bulk_create(results)
    allocations = list(ResourceAllocation.objects.filter(request_item__request=request, allocation_status="reserved"))
    needs = resource_needs(capacity_inputs(request))
    changes = {pool: dict.fromkeys(RESOURCE_FIELDS, Decimal(0)) for pool in needs}
    for allocation in allocations:
        row = rows[allocation.request_item_id]
        fulfilled = actual[row.pk]
        for code, field in RESOURCE_FIELDS.items():
            allocated = getattr(allocation, field)
            consumed = getattr(row.virtual_resource_details, field) * fulfilled
            changes[allocation.resource_pool_id][code] += consumed - allocated
            setattr(allocation, field, consumed)
        allocation.allocation_status = "allocated" if fulfilled else "released"
        if fulfilled < row.quantity:
            allocation.released_at = now
    adjust_capacities(locked_capacities(needs), changes)
    ResourceAllocation.objects.bulk_update(allocations, [*RESOURCE_FIELDS.values(), "allocation_status", "released_at"])
    execution.execution_status = "completed"
    execution.completed_at = now
    execution.execution_comment = data.get("comment", "")
    execution.save(update_fields=["execution_status", "completed_at", "execution_comment"])


@transaction.atomic
def transition(request, user, data):
    request = Request.objects.select_for_update().select_related("status", "department").get(pk=request.pk)
    action = data["action"]
    comment = data.get("comment", "")
    if action not in available_actions(request, user):
        raise PermissionDenied("Это действие недоступно для вашей роли или текущего статуса.")
    if action in ("return", "reject") and not comment:
        raise ValidationError({"comment": "Укажите причину решения."})
    old_status = request.status
    now = timezone.now()
    next_state = {
        "submit": Status.MANAGER, "to_it": Status.IT, "return": Status.REVISION,
        "to_owner": Status.OWNER, "it_approve": Status.FINAL, "owner_approve": Status.FINAL,
        "approve": Status.APPROVED, "reject": Status.REJECTED, "start": Status.IN_PROGRESS,
        "complete": Status.EXECUTED, "close": Status.CLOSED,
    }[action]

    owner_step = pending_owner(request, user) if old_status.status_code == Status.OWNER else None
    if action == "submit":
        data_in = validated_request(input_from_request(request))
        request.total_cost, positions = quote(data_in["items"], request.planning_year, request.department)
        save_prices(request, data_in["items"], positions, replace=False)
        request.submitted_at = now
    if action in ("it_approve", "owner_approve"):
        assert_available(availability(resource_needs(capacity_inputs(request))))
    if action == "approve":
        reserve(request, now)
    if action == "start":
        Execution.objects.create(
            request=request, executor=user, execution_status="started", started_at=now,
        )
    if action == "complete":
        complete_execution(request, user, data, now)
    if action == "close":
        request.closed_at = now

    step = (request.approvals.order_by("-step_number").values_list("step_number", flat=True).first() or 0) + 1
    if owner_step:
        approval = owner_step
        approval.decision = "owner_approve" if action == "owner_approve" else "owner_return"
        approval.comment = comment
        approval.decided_at = now
        approval.save(update_fields=["decision", "comment", "decided_at"])
        pending = request.approvals.filter(decision="owner_pending")
        if action == "return":
            pending.update(decision="owner_cancelled", decided_at=now)
        elif pending.exists():
            next_state = Status.OWNER
    else:
        approval = Approval.objects.create(
            request=request, step_number=step, decision=action, approver=user, comment=comment, decided_at=now,
        )
    if action == "to_owner":
        for owner_id in sorted(route_owners(request) - {user.pk}):
            step += 1
            Approval.objects.create(request=request, step_number=step, decision="owner_pending", approver_id=owner_id)
    if comment:
        RequestComment.objects.create(request=request, user=user, approval=approval, comment_text=comment)
    request.status = get_status(next_state)
    request.save(update_fields=["status", "submitted_at", "total_cost", "closed_at", "updated_at"])
    label = ACTIONS[action]
    record_history(request, user, old_status, f"{label}. {comment}" if comment else label)
    return request
