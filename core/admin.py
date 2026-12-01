from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm

from .models import Department, PriceRate, ResourceCapacity, ResourceOwner, ResourcePool, Role, User, UserRole


class AccountCreationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("email", "full_name", "department")


class AccountChangeForm(UserChangeForm):
    class Meta(UserChangeForm.Meta):
        model = User
        fields = "__all__"


class UserRoleInline(admin.TabularInline):
    model = UserRole
    extra = 0


@admin.register(User)
class AccountAdmin(UserAdmin):
    form = AccountChangeForm
    add_form = AccountCreationForm
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Профиль", {"fields": ("full_name", "department", "position")}),
        ("Доступ", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Вход", {"fields": ("last_login",)}),
    )
    add_fieldsets = (
        (None, {"fields": ("email", "full_name", "department", "password1", "password2")}),
    )
    readonly_fields = ("last_login",)
    ordering = ("email",)
    search_fields = ("email", "full_name")
    list_display = ("email", "full_name", "department", "is_active", "is_staff")
    list_filter = ("department", "is_active", "is_staff")
    inlines = (UserRoleInline,)


@admin.register(PriceRate)
class PriceRateAdmin(admin.ModelAdmin):
    list_display = ("resource_type", "unit_price", "currency", "billing_period", "valid_from", "valid_to")
    list_filter = ("resource_type", "billing_period")


@admin.register(ResourceCapacity)
class CapacityAdmin(admin.ModelAdmin):
    list_display = ("resource_pool", "resource_type", "total_capacity", "allocated_capacity", "unit")
    list_filter = ("resource_pool", "resource_type")


admin.site.register([Department, Role, ResourcePool, ResourceOwner])
admin.site.site_header = "Планирование ИТ-потребностей"
admin.site.index_title = "Пользователи и справочники"
