from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0034_chatconversation_store'),
    ]

    operations = [
        migrations.AddField(
            model_name='chatconversation',
            name='vendor_typing_since',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='chatconversation',
            name='vendor_typing_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
