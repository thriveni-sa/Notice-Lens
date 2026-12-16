-- =============================================================================
-- NoticeLens – Supabase Migration 006: Grant private schema usage to service_role
-- =============================================================================

GRANT USAGE ON SCHEMA private TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION private.is_approved_admin() TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION private.is_active_approved_user() TO authenticated, service_role;
