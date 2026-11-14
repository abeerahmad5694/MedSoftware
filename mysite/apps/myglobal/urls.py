from django.urls import path
from .views import global_inline_modal, local_storage_utills, page_not_found, clear_data, import_export, data_backup

urlpatterns = [
    path('page_not_found/', page_not_found.page_not_found, name='page_not_found'),
    path('lookup/<str:app_label>/<str:model_name>/', global_inline_modal.generic_lookup_create, name='generic_lookup_create'),
    path('fetch_full_model/<str:app_label>/<str:model_name>/', local_storage_utills.fetch_full_model, name='fetch_full_model'),
    path('sync_indexdb/<str:app_label>/<str:model_name>/', local_storage_utills.sync_indexdb, name='sync_indexdb'),

    # Data Clear & Truncate Module
    path('clear-data/', clear_data.clear_data_page, name='clear_data_page'),
    path('api/clear-data/', clear_data.execute_clear_data, name='execute_clear_data'),
    path('api/data-counts/', clear_data.get_data_counts, name='get_data_counts'),

    # Data Import & Export Module
    path('import-export/', import_export.import_export_page, name='import_export_page'),
    path('api/import-export/upload-preview/', import_export.upload_csv_preview, name='import_export_upload_preview'),
    path('api/import-export/execute-import/', import_export.execute_import, name='import_export_execute_import'),
    path('api/import-export/export-csv/', import_export.export_csv, name='import_export_csv'),
    path('api/import-export/download-template/', import_export.download_template, name='import_export_download_template'),

    # Data Backup Module
    path('data-backup/', data_backup.data_backup_page, name='data_backup_page'),
    path('api/data-backup/execute/', data_backup.execute_backup, name='execute_backup'),
    path('api/data-backup/restore/', data_backup.execute_restore, name='execute_restore'),
    path('api/data-backup/list/', data_backup.list_backups_api, name='list_backups_api'),
    path('api/data-backup/download/<str:filename>/', data_backup.download_backup_file, name='download_backup_file'),
    path('api/data-backup/delete/', data_backup.delete_backup_file, name='delete_backup_file'),
    path('api/data-backup/save-settings/', data_backup.save_settings_api, name='save_settings_api'),
    path('api/data-backup/test-paths/', data_backup.test_paths_api, name='test_paths_api'),
]
