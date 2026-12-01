from django.db import models
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.contrib.auth.base_user import BaseUserManager
from .constants import Category


# 1. Подразделение
class Department(models.Model):
    department_id = models.BigAutoField(primary_key=True)
    department_name = models.CharField(max_length=150, unique=True)
    department_code = models.CharField(max_length=30, unique=True)
    current_waf_services = models.PositiveIntegerField(default=0)
    current_neuro_users = models.PositiveIntegerField(default=0)
    description = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.department_name


# Менеджер пользователей
class CustomUserManager(BaseUserManager):

    def create_user(self, email, full_name, password=None, **extra_fields):
        if not email:
            raise ValueError("Необходимо указать email")

        email = self.normalize_email(email)

        user = self.model(
            email=email,
            full_name=full_name,
            **extra_fields
        )

        user.set_password(password)
        user.save(using=self._db)

        return user

    def create_superuser(self, email, full_name, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)

        return self.create_user(
            email=email,
            full_name=full_name,
            password=password,
            **extra_fields
        )


# 2. Пользователь
class User(AbstractBaseUser, PermissionsMixin):
    user_id = models.BigAutoField(primary_key=True)

    full_name = models.CharField(max_length=200)

    email = models.EmailField(max_length=254, unique=True)

    password = models.CharField(
        max_length=255,
        db_column="password_hash"
    )

    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="users"
)

    position = models.CharField(max_length=150, blank=True)

    is_active = models.BooleanField(default=True)

    is_staff = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)

    roles = models.ManyToManyField(
        "Role",
        through="UserRole",
        related_name="users",
        blank=True
    )

    objects = CustomUserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name", "department"]

    def __str__(self):
        return self.full_name


# 3. Роль
class Role(models.Model):
    role_id = models.BigAutoField(primary_key=True)

    role_name = models.CharField(max_length=50, unique=True)

    description = models.CharField(max_length=255, blank=True)

    def __str__(self):
        return self.description or self.role_name


# 4. Роль пользователя
class UserRole(models.Model):
    user_role_id = models.BigAutoField(primary_key=True)

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="user_roles"
    )

    role = models.ForeignKey(
        Role,
        on_delete=models.CASCADE,
        related_name="user_roles"
    )

    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "role"],
                name="unique_user_role"
            )
        ]

    def __str__(self):
        return f"{self.user} — {self.role}"


# 5. Статус заявки
class RequestStatus(models.Model):
    request_status_id = models.BigAutoField(primary_key=True)
    status_code = models.CharField(max_length=40, unique=True)
    status_name = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True)

    def __str__(self):
        return self.status_name


# 6. Заявка
class Request(models.Model):
    request_id = models.BigAutoField(primary_key=True)
    request_number = models.CharField(max_length=30, unique=True)
    title = models.CharField(max_length=200)
    planning_year = models.PositiveSmallIntegerField(default=2027)
    description = models.TextField(blank=True)
    total_cost = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="requests"
    )
    author = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="created_requests"
    )
    manager = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="managed_requests"
    )
    status = models.ForeignKey(
        RequestStatus,
        on_delete=models.PROTECT,
        related_name="requests"
    )

    def __str__(self):
        return self.request_number


# 7. Позиция заявки
class RequestItem(models.Model):
    request_item_id = models.BigAutoField(primary_key=True)
    category = models.CharField(max_length=20, choices=Category.choices)
    item_name = models.CharField(max_length=200)
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    unit = models.CharField(max_length=30)
    estimated_unit_price = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        null=True,
        blank=True
    )
    estimated_total = models.DecimalField(max_digits=15, decimal_places=2)
    description = models.TextField(blank=True)
    recipients = models.CharField(max_length=500, blank=True)
    purchase_quarter = models.PositiveSmallIntegerField(null=True, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    tokens_per_day = models.PositiveBigIntegerField(null=True, blank=True)
    working_days = models.PositiveSmallIntegerField(null=True, blank=True)
    expected_savings = models.CharField(max_length=500, blank=True)
    current_quantity = models.PositiveIntegerField(default=0)
    cost_breakdown = models.JSONField(default=dict, blank=True)

    request = models.ForeignKey(
        Request,
        on_delete=models.CASCADE,
        related_name="items"
    )
    price_rate = models.ForeignKey(
        "PriceRate",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="request_items"
    )

    def __str__(self):
        return self.item_name


# 8. Характеристики оборудования
class EquipmentDetails(models.Model):
    equipment_detail_id = models.BigAutoField(primary_key=True)
    equipment_type = models.CharField(max_length=100)
    manufacturer = models.CharField(max_length=100, blank=True)
    model = models.CharField(max_length=150, blank=True)
    specifications = models.TextField(blank=True)
    justification = models.TextField()
    is_domestic = models.BooleanField(default=False)

    request_item = models.OneToOneField(
        RequestItem,
        on_delete=models.CASCADE,
        related_name="equipment_details"
    )

    def __str__(self):
        return self.equipment_type


# 9. Характеристики программного обеспечения
class SoftwareDetails(models.Model):
    software_detail_id = models.BigAutoField(primary_key=True)
    software_name = models.CharField(max_length=200)
    software_type = models.CharField(max_length=100)
    license_type = models.CharField(max_length=100, blank=True)
    license_term = models.CharField(max_length=50, blank=True)
    is_domestic = models.BooleanField(default=False)
    justification = models.TextField()

    request_item = models.OneToOneField(
        RequestItem,
        on_delete=models.CASCADE,
        related_name="software_details"
    )

    def __str__(self):
        return self.software_name


# 10. Запрос виртуальных ресурсов
class VirtualResourceDetails(models.Model):
    virtual_resource_detail_id = models.BigAutoField(primary_key=True)
    vcpu = models.DecimalField(max_digits=12, decimal_places=2)
    ram_gb = models.DecimalField(max_digits=12, decimal_places=2)
    hdd_gb = models.DecimalField(max_digits=12, decimal_places=2)
    duration_months = models.IntegerField()
    resource_pool = models.ForeignKey(
        "ResourcePool", on_delete=models.PROTECT, null=True, blank=True,
        related_name="virtual_requests",
    )

    request_item = models.OneToOneField(
        RequestItem,
        on_delete=models.CASCADE,
        related_name="virtual_resource_details"
    )

    def __str__(self):
        return f"Виртуальные ресурсы: {self.request_item.item_name}"


# 11. Пул ресурсов
class ResourcePool(models.Model):
    resource_pool_id = models.BigAutoField(primary_key=True)
    pool_name = models.CharField(max_length=150, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.pool_name


# 12. Ёмкость ресурсов
class ResourceCapacity(models.Model):
    resource_capacity_id = models.BigAutoField(primary_key=True)
    resource_type = models.CharField(max_length=10)
    total_capacity = models.DecimalField(max_digits=15, decimal_places=2)
    allocated_capacity = models.DecimalField(max_digits=15, decimal_places=2)
    unit = models.CharField(max_length=20)
    updated_at = models.DateTimeField(auto_now=True)

    resource_pool = models.ForeignKey(
        ResourcePool,
        on_delete=models.CASCADE,
        related_name="capacities"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["resource_pool", "resource_type"], name="unique_pool_resource_type"),
            models.CheckConstraint(
                condition=models.Q(allocated_capacity__gte=0, total_capacity__gte=models.F("allocated_capacity")),
                name="resource_capacity_in_range",
            ),
        ]

    def __str__(self):
        return f"{self.resource_pool} — {self.resource_type}"


# 13. Владелец ресурса
class ResourceOwner(models.Model):
    resource_owner_id = models.BigAutoField(primary_key=True)
    resource_type = models.CharField(max_length=20)
    is_active = models.BooleanField(default=True)
    assigned_at = models.DateTimeField(auto_now_add=True)

    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="owned_resources"
    )
    resource_pool = models.ForeignKey(
        ResourcePool,
        on_delete=models.PROTECT,
        related_name="owners"
    )

    def __str__(self):
        return f"{self.user} — {self.resource_pool}"


# 14. Тариф
class PriceRate(models.Model):
    price_rate_id = models.BigAutoField(primary_key=True)
    resource_type = models.CharField(max_length=10)
    unit_price = models.DecimalField(max_digits=15, decimal_places=4)
    currency = models.CharField(max_length=3)
    billing_period = models.CharField(max_length=20)
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)

    def __str__(self):
        return f"{self.resource_type} — {self.unit_price} {self.currency}"


# 15. Согласование
class Approval(models.Model):
    approval_id = models.BigAutoField(primary_key=True)
    step_number = models.IntegerField()
    decision = models.CharField(max_length=20)
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    request = models.ForeignKey(
        Request,
        on_delete=models.CASCADE,
        related_name="approvals"
    )
    approver = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="approvals"
    )

    def __str__(self):
        return f"{self.request} — этап {self.step_number}"


# 16. Комментарий к заявке
class RequestComment(models.Model):
    request_comment_id = models.BigAutoField(primary_key=True)
    comment_text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    request = models.ForeignKey(
        Request,
        on_delete=models.CASCADE,
        related_name="comments"
    )
    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="request_comments"
    )
    approval = models.ForeignKey(
        Approval,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="comments"
    )

    def __str__(self):
        return f"Комментарий к {self.request}"


# 17. Исполнение заявки
class Execution(models.Model):
    execution_id = models.BigAutoField(primary_key=True)
    execution_status = models.CharField(max_length=20)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    execution_comment = models.TextField(blank=True)

    request = models.OneToOneField(
        Request,
        on_delete=models.CASCADE,
        related_name="execution"
    )
    executor = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="executions"
    )

    def __str__(self):
        return f"Исполнение заявки {self.request}"


# 18. Исполненная позиция
class ExecutionItem(models.Model):
    execution_item_id = models.BigAutoField(primary_key=True)
    fulfilled_quantity = models.DecimalField(max_digits=12, decimal_places=2)
    execution_comment = models.TextField(blank=True)

    execution = models.ForeignKey(
        Execution,
        on_delete=models.CASCADE,
        related_name="items"
    )
    request_item = models.ForeignKey(
        RequestItem,
        on_delete=models.PROTECT,
        related_name="execution_items"
    )

    def __str__(self):
        return f"Исполненная позиция {self.request_item}"


# 19. Выделение ресурсов
class ResourceAllocation(models.Model):
    resource_allocation_id = models.BigAutoField(primary_key=True)
    vcpu = models.DecimalField(max_digits=15, decimal_places=2)
    ram_gb = models.DecimalField(max_digits=15, decimal_places=2)
    hdd_gb = models.DecimalField(max_digits=15, decimal_places=2)
    allocation_status = models.CharField(max_length=20)
    allocated_at = models.DateTimeField(null=True, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)

    request_item = models.ForeignKey(
        RequestItem,
        on_delete=models.CASCADE,
        related_name="resource_allocations"
    )
    resource_pool = models.ForeignKey(
        ResourcePool,
        on_delete=models.PROTECT,
        related_name="allocations"
    )

    def __str__(self):
        return f"Выделение ресурсов для {self.request_item}"


# 20. История изменения статусов
class StatusHistory(models.Model):
    status_history_id = models.BigAutoField(primary_key=True)
    comment = models.TextField(blank=True)
    changed_at = models.DateTimeField(auto_now_add=True)

    request = models.ForeignKey(
        Request,
        on_delete=models.CASCADE,
        related_name="status_history"
    )
    old_status = models.ForeignKey(
        RequestStatus,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="old_status_history"
    )
    new_status = models.ForeignKey(
        RequestStatus,
        on_delete=models.PROTECT,
        related_name="new_status_history"
    )
    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="status_changes"
    )

    def __str__(self):
        return f"{self.request}: {self.new_status}"
