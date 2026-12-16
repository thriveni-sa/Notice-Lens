-- =============================================================================
-- NoticeLens – Supabase Migration 005: Move Auth Trigger to Private Schema
-- =============================================================================

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
DROP FUNCTION IF EXISTS public.handle_new_auth_user();

CREATE OR REPLACE FUNCTION private.handle_new_auth_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_full_name TEXT;
    v_phone TEXT;
    v_college TEXT;
BEGIN
    v_full_name := COALESCE(
        NULLIF(btrim(NEW.raw_user_meta_data ->> 'full_name'), ''),
        split_part(COALESCE(NEW.email, 'Student'), '@', 1)
    );
    v_phone := NULLIF(btrim(NEW.raw_user_meta_data ->> 'phone'), '');
    v_college := COALESCE(
        NULLIF(btrim(NEW.raw_user_meta_data ->> 'college_name'), ''),
        'SJC Institute of Technology'
    );

    INSERT INTO public.profiles (
        id,
        full_name,
        email,
        role,
        approval_status,
        is_active,
        must_change_password,
        phone,
        college_name
    )
    VALUES (
        NEW.id,
        left(v_full_name, 120),
        lower(COALESCE(NEW.email, '')),
        'student',
        'pending',
        FALSE,
        FALSE,
        v_phone,
        left(v_college, 150)
    )
    ON CONFLICT (id) DO NOTHING;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION private.handle_new_auth_user() FROM PUBLIC, anon, authenticated;

CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW
    EXECUTE FUNCTION private.handle_new_auth_user();
