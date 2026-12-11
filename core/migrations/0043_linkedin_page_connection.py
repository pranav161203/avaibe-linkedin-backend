"""A company page's connection to LinkedIn's Community Management API: its tokens (encrypted) and the state of its data
sync (apps/linkedin_connect/services/connection.py)."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0042_avaibe_market_profile'),
    ]

    operations = [
        migrations.CreateModel(
            name='PageConnection',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('access_token_enc', models.TextField()),
                ('expires_at', models.DateTimeField()),
                ('refresh_token_enc', models.TextField(blank=True, default='')),
                ('refresh_expires_at', models.DateTimeField(blank=True, null=True)),
                ('connected_at', models.DateTimeField()),
                ('page_choices', models.JSONField(blank=True, default=list)),
                ('sync_status', models.CharField(blank=True, default='', max_length=10)),
                ('sync_started_at', models.DateTimeField(blank=True, null=True)),
                ('last_synced_at', models.DateTimeField(blank=True, null=True)),
                ('sync_error', models.CharField(blank=True, default='', max_length=300)),
                ('sync_summary', models.JSONField(blank=True, default=dict)),
                ('account', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='linkedin_connection', to='core.account')),
                ('connected_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'linkedin_page_connections',
            },
        ),
    ]
