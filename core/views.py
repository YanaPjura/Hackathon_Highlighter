from django.contrib.auth.decorators import login_required
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, render
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .constants import Category, RoleCode, Status
from .models import ResourcePool
from .pricing import availability, quote, resource_needs
from .serializers import RequestInput, RequestSummary, TransitionInput, item_input
from .workflow import (
    ACTIONS, available_actions, capacity_inputs, editable, ensure_employee, item_objects, save_request,
    transition, user_roles, visible_requests,
)


@api_view(["GET"])
@permission_classes([AllowAny])
def health_check(request):
    return Response({"status": "ok", "message": "Backend работает"})


@login_required
def workspace(request, mode="list", pk=None):
    if pk is not None:
        get_object_or_404(visible_requests(request.user), pk=pk)
    get_token(request)
    context = {
        "mode": mode,
        "request_id": pk or "",
        "can_create": RoleCode.EMPLOYEE in user_roles(request.user),
        "roles_label": ", ".join(label for code, label in RoleCode.choices if code in user_roles(request.user)),
    }
    return render(request, "workspace.html", context)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def metadata(request):
    user = request.user
    return Response({
        "author": user.full_name,
        "department": user.department.department_name,
        "current_waf": user.department.current_waf_services,
        "current_neuro": user.department.current_neuro_users,
        "categories": Category.choices,
        "statuses": Status.choices,
        "pools": list(ResourcePool.objects.filter(is_active=True).order_by("pool_name").values("pk", "pool_name")),
    })


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def request_list(request):
    if request.method == "POST":
        row = save_request(request.user, request.data)
        return Response(RequestSummary(row).data, status=status.HTTP_201_CREATED)
    rows = visible_requests(request.user).order_by("-updated_at", "-pk")
    return Response(RequestSummary(rows, many=True).data)


@api_view(["GET", "PUT", "PATCH"])
@permission_classes([IsAuthenticated])
def request_detail(request, pk):
    row = get_object_or_404(visible_requests(request.user), pk=pk)
    if request.method != "GET":
        row = save_request(request.user, request.data, request=row, partial=request.method == "PATCH")
    return Response(detail_data(row, request.user))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def request_quote(request):
    ensure_employee(request.user)
    serializer = RequestInput(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    total, positions = quote(data["items"], data["planning_year"], request.user.department)
    return Response({
        "total_cost": str(total),
        "items": [
            {
                "item_name": item["item_name"], "category": item["category"], "quantity": item["quantity"],
                "unit": prices["unit"], "estimated_total": str(prices["estimated_total"]),
                "estimated_unit_price": str(prices["estimated_unit_price"]),
                "cost_breakdown": prices["cost_breakdown"],
            }
            for item, prices in zip(data["items"], positions)
        ],
        "resources": availability(resource_needs(data["items"])),
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def request_transition(request, pk):
    row = get_object_or_404(visible_requests(request.user), pk=pk)
    serializer = TransitionInput(data=request.data)
    serializer.is_valid(raise_exception=True)
    row = transition(row, request.user, serializer.validated_data)
    return Response(detail_data(row, request.user))


def detail_data(row, user):
    items = [
        {
            **item_input(item),
            "request_item_id": item.pk,
            "unit": item.unit,
            "estimated_total": str(item.estimated_total),
            "estimated_unit_price": str(item.estimated_unit_price) if item.estimated_unit_price is not None else None,
            "cost_breakdown": item.cost_breakdown,
        }
        for item in item_objects(row)
    ]
    history = [
        {
            "old_status": entry.old_status.status_name if entry.old_status_id else "",
            "new_status": entry.new_status.status_name,
            "user": entry.user.full_name,
            "comment": entry.comment,
            "changed_at": entry.changed_at,
        }
        for entry in row.status_history.select_related("old_status", "new_status", "user").order_by("changed_at", "pk")
    ]
    comments = [
        {"user": entry.user.full_name, "text": entry.comment_text, "created_at": entry.created_at}
        for entry in row.comments.select_related("user").order_by("created_at", "pk")
    ]
    execution = None
    if hasattr(row, "execution"):
        entry = row.execution
        execution = {
            "executor": entry.executor.full_name, "started_at": entry.started_at,
            "completed_at": entry.completed_at, "comment": entry.execution_comment,
            "items": [
                {"name": item.request_item.item_name, "quantity": str(item.fulfilled_quantity),
                 "requested": str(item.request_item.quantity), "comment": item.execution_comment}
                for item in entry.items.select_related("request_item").order_by("pk")
            ],
        }
    resources = []
    if row.status.status_code in (Status.DRAFT, Status.MANAGER, Status.IT, Status.OWNER, Status.REVISION, Status.FINAL):
        # Older drafts may need to be updated before they have a selected pool.
        if all(item.get("virtual_resource_details", {}).get("resource_pool") for item in items if item["category"] == Category.VIRTUAL):
            resources = availability(resource_needs(capacity_inputs(row)))
    return {
        **RequestSummary(row).data, "items": items, "history": history, "comments": comments,
        "execution": execution, "resources": resources, "editable": editable(row, user),
        "actions": [{"code": key, "label": ACTIONS[key]} for key in available_actions(row, user)],
        "pending_owners": list(row.approvals.filter(decision="owner_pending").values_list("approver__full_name", flat=True)),
    }
