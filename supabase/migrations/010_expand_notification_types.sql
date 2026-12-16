-- Phase 4 Migration 010: Expand notification_type CHECK constraint for Phase 4 Notification System
-- Preserves existing values ('deadline', 'event', 'system') and adds notice/reminder/announcement types.

ALTER TABLE public.notifications
    DROP CONSTRAINT IF EXISTS chk_notification_type;

ALTER TABLE public.notifications
    ADD CONSTRAINT chk_notification_type
    CHECK (
        notification_type IN (
            'deadline',
            'event',
            'system',
            'reminder',
            'notice_published',
            'important_notice',
            'notice_updated',
            'admin_announcement'
        )
    );
