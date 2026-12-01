from django.db import migrations


STATUSES = [
    ("draft", "Черновик"),
    ("manager_review", "На согласовании руководителя"),
    ("it_review", "На согласовании ИТ"),
    ("owner_review", "На согласовании владельца ресурса"),
    ("revision", "На доработке"),
    ("final_review", "На утверждении"),
    ("approved", "Утверждена"),
    ("in_progress", "В исполнении"),
    ("executed", "Исполнена"),
    ("closed", "Закрыта"),
    ("rejected", "Отклонена"),
]


def create_catalog(apps, schema_editor):
    alias = schema_editor.connection.alias
    statuses = apps.get_model("core", "RequestStatus").objects.using(alias)
    roles = apps.get_model("core", "Role").objects.using(alias)
    for code, label in STATUSES:
        statuses.update_or_create(status_code=code, defaults={"status_name": label})
    for code, label in (
        ("employee", "Сотрудник"), ("manager", "Руководитель"),
        ("it", "ИТ-специалист"), ("admin", "Администратор"),
    ):
        roles.get_or_create(role_name=code, defaults={"description": label})


class Migration(migrations.Migration):
    dependencies = [("core", "0002_department_current_neuro_users_and_more")]
    operations = [migrations.RunPython(create_catalog, migrations.RunPython.noop)]
