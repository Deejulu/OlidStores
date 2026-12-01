import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0027_notification_store_and_more'),
        ('stores', '0016_remove_invitetoken_stores_invi_email_3c6ee7_idx_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='customuser',
            name='is_admin_created',
            field=models.BooleanField(
                default=False, db_index=True,
                help_text='Account was created by a superuser, bypassing signup verification'
            ),
        ),
        migrations.AlterField(
            model_name='notification',
            name='store',
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='notifications',
                to='stores.store',
                help_text="Scopes this notification to a specific vendor's shop",
            ),
        ),
        migrations.CreateModel(
            name='NotificationPreference',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('notification_type', models.CharField(choices=[('order', 'Order notifications'), ('chat', 'Chat message notifications'), ('vendor', 'Payout notifications')], db_index=True, max_length=20)),
                ('enabled', models.BooleanField(blank=True, default=True, help_text='False means the user has explicitly opted out of this type.')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='notification_preferences', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'indexes': [models.Index(fields=['user', 'notification_type'], name='users_notif_user_id_ed89f0_idx')],
                'constraints': [models.UniqueConstraint(fields=('user', 'notification_type'), name='unique_notification_preference_per_user_type')],
            },
        ),
    ]
