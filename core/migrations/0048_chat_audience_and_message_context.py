from django.db import migrations, models


def scope_existing_replies(apps, schema_editor):
	ChatAutoReply = apps.get_model('core', 'ChatAutoReply')
	ChatAutoReply.objects.filter(category='general').update(audience='all')
	ChatAutoReply.objects.exclude(category='general').update(audience='customer')


def restore_unscoped_replies(apps, schema_editor):
	ChatAutoReply = apps.get_model('core', 'ChatAutoReply')
	ChatAutoReply.objects.update(audience='all')


class Migration(migrations.Migration):

	dependencies = [
		('core', '0047_alter_sitecontent_background_style'),
	]

	operations = [
		migrations.AddField(
			model_name='chatautoreply',
			name='audience',
			field=models.CharField(
				choices=[
					('all', 'All audiences'),
					('customer', 'Customer'),
					('vendor', 'Vendor'),
					('admin', 'Admin'),
				],
				default='customer',
				help_text='Only send this reply in the selected assistant context.',
				max_length=10,
			),
		),
		migrations.AddField(
			model_name='chatmessage',
			name='assistant_mode',
			field=models.CharField(
				blank=True,
				choices=[
					('admin', 'Admin'),
					('vendor', 'Vendor'),
					('customer', 'Customer'),
				],
				default='',
				help_text='Authorized GEM context used for this message, if applicable.',
				max_length=10,
			),
		),
		migrations.RunPython(scope_existing_replies, restore_unscoped_replies),
	]
