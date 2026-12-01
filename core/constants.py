from django.db import models


class RoleCode(models.TextChoices):
    EMPLOYEE = "employee", "Сотрудник"
    MANAGER = "manager", "Руководитель"
    IT = "it", "ИТ-специалист"
    ADMIN = "admin", "Администратор"


class Status(models.TextChoices):
    DRAFT = "draft", "Черновик"
    MANAGER = "manager_review", "На согласовании руководителя"
    IT = "it_review", "На согласовании ИТ"
    OWNER = "owner_review", "На согласовании владельца ресурса"
    REVISION = "revision", "На доработке"
    FINAL = "final_review", "На утверждении"
    APPROVED = "approved", "Утверждена"
    IN_PROGRESS = "in_progress", "В исполнении"
    EXECUTED = "executed", "Исполнена"
    CLOSED = "closed", "Закрыта"
    REJECTED = "rejected", "Отклонена"


class Category(models.TextChoices):
    EQUIPMENT = "equipment", "Оборудование"
    VIRTUAL = "virtual", "Виртуальные мощности"
    SOFTWARE = "software", "Программное обеспечение"
    WAF = "waf", "Публикация веб-сервисов"
    LLM = "llm", "Доступ к локальным LLM"
    NEURO = "neuro", "Лицензии на нейроплатформы"


RESOURCE_FIELDS = {"vcpu": "vcpu", "ram": "ram_gb", "hdd": "hdd_gb"}
RESOURCE_LABELS = {"vcpu": "vCPU", "ram": "RAM, ГБ", "hdd": "HDD, ГБ"}
EDITABLE = (Status.DRAFT, Status.REVISION)
