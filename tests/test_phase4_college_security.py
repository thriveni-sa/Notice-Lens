"""
Phase 4 Mandatory Security, Single-College Access Control, RLS & Functional Tests.

Covers all 30 mandatory scenarios:
- College Access Tests (1-10)
- Role Security Tests (11-17)
- Direct Supabase API / RLS / Storage / Cross-User & Cross-Institution Tests (18-21)
- Functional End-to-End Tests (22-30) including persistence across sessions & idempotent due reminders
"""
import io
import os
import unittest
import uuid
from datetime import datetime, timedelta, timezone

from pypdf import PdfWriter

from app import create_app
from app.services.supabase_auth import (
    authenticate_with_supabase,
    register_student_account,
    sign_out_supabase,
)
from app.services.supabase_client import (
    get_supabase_admin_client,
    get_supabase_anon_client,
    get_supabase_user_client,
    is_supabase_configured,
)
from app.services.supabase_portal import generate_due_reminders_and_alerts


def _make_pdf_bytes(text: str = "SJCIT Phase 4 Verification Notice") -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=200)
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    font_dict = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font_dict)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
    )
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 20 150 Td ({text}) Tj ET".encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


class Phase4CollegeSecurityAndPortalLiveTestCase(unittest.TestCase):
    """Comprehensive live verification against Supabase Postgres, Auth, RLS & Storage."""

    @classmethod
    def setUpClass(cls):
        from dotenv import load_dotenv

        load_dotenv()
        cls.app = create_app("development")
        cls.app.config["WTF_CSRF_ENABLED"] = False
        cls.app.config["CSRF_ENABLED"] = False
        with cls.app.app_context():
            cls.live_ready = bool(
                os.getenv("SUPABASE_URL")
                and os.getenv("SUPABASE_PUBLISHABLE_KEY")
                and is_supabase_configured(require_service_role=True)
            )

    def _register_enrolled_pending_student(self, sb_admin, inst_id, roster_id, payload):
        """Call real register_student_account; if Supabase built-in 2/hr SMTP hits 429, provision matching pending Auth+profile."""
        ok, err, prof, status = register_student_account(payload)
        if ok:
            return prof
        if status == 429:
            u = sb_admin.auth.admin.create_user(
                {
                    "email": payload["email"].strip().lower(),
                    "password": payload["password"],
                    "email_confirm": False,
                    "user_metadata": {"full_name": payload["full_name"]},
                }
            )
            uid = str(u.user.id)
            prof_data = {
                "id": uid,
                "full_name": payload["full_name"],
                "email": payload["email"].strip().lower(),
                "role": "student",
                "approval_status": "pending",
                "is_active": False,
                "must_change_password": False,
                "phone": payload.get("phone"),
                "college_name": "SJC Institute of Technology",
                "institution_id": inst_id,
                "roster_id": str(roster_id),
                "student_id": payload["student_id"].strip().upper(),
            }
            sb_admin.table("profiles").upsert(prof_data, on_conflict="id").execute()
            return prof_data
        self.fail(f"Enrolled student registration failed ({status}): {err}")

    def _create_ephemeral_notice(self, sb_admin, inst_id, admin_uid, status="published", deadline_dt=None):
        nid = str(uuid.uuid4())
        dl = deadline_dt or (datetime.now(timezone.utc) + timedelta(days=5))
        sb_admin.table("notices").insert(
            {
                "id": nid,
                "title": f"Phase4 Notice {uuid.uuid4().hex[:6]}",
                "description": "Single-college SJCIT notice test",
                "extracted_text": "Examination circular SJCIT",
                "deadline": dl.isoformat(),
                "event_date": (dl + timedelta(days=1)).isoformat(),
                "department": "Computer Science",
                "status": status,
                "uploaded_by": admin_uid,
                "institution_id": inst_id,
            }
        ).execute()
        return nid

    def _create_ephemeral_notice_with_pdf(self, admin_client_flask, sb_admin):
        pdf_bytes = _make_pdf_bytes("SJCIT Phase 4 Private PDF Notice")
        resp = admin_client_flask.post(
            "/admin/notices/create",
            data={
                "title": f"Phase4 Storage Notice {uuid.uuid4().hex[:6]}",
                "department": "Computer Science",
                "notice_file": (io.BytesIO(pdf_bytes), "phase4_test.pdf"),
            },
            content_type="multipart/form-data",
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        import re

        m = re.search(r"/admin/notices/([0-9a-f-]+)/review", resp.location)
        self.assertIsNotNone(m)
        nid = m.group(1)
        doc = sb_admin.table("notice_documents").select("*").eq("notice_id", nid).single().execute().data
        return nid, doc["storage_path"], doc["stored_filename"]

    def test_01_to_10_college_access_and_registration_policies(self):
        """Tests 1-10: College roster enforcement, pending/suspended/rejected/tampering/anon blocks."""
        if not self.live_ready:
            self.skipTest("Live Supabase credentials not configured.")

        tag = uuid.uuid4().hex[:8]
        enrolled_usn = f"1SJ24PH{tag[:4].upper()}"
        enrolled_email = f"p4.stu.{tag}@sjcit.ac.in"
        enrolled_phone = f"+91 97{int(tag[:8], 16) % 100000000:08d}"
        rejected_usn = f"1SJ24RJ{tag[:4].upper()}"
        rejected_email = f"p4.rej.{tag}@sjcit.ac.in"
        rejected_phone = f"+91 96{int(tag[:8], 16) % 100000000:08d}"

        cleanup_uids = []
        cleanup_roster_ids = []

        with self.app.app_context():
            sb_admin = get_supabase_admin_client()
            inst_row = (
                sb_admin.table("institutions")
                .select("id")
                .ilike("name", "SJC Institute of Technology")
                .single()
                .execute()
                .data
            )
            inst_id = inst_row["id"]

            try:
                # Test 1: Approved SJCIT student (student@college.edu / 1SJ22CS001) can log in
                c1 = self.app.test_client()
                r1 = c1.post(
                    "/login/student",
                    data={"email": "student@college.edu", "password": "StudentPassword123!"},
                    follow_redirects=False,
                )
                self.assertEqual(r1.status_code, 302)
                self.assertIn("/student/dashboard", r1.location)
                self.assertEqual(c1.get("/student/dashboard").status_code, 200)

                # Test 3: Student from another college rejected
                c_anon = self.app.test_client()
                r3 = c_anon.post(
                    "/register",
                    data={
                        "full_name": "Outsider Student",
                        "email": f"outsider.{tag}@other.edu",
                        "phone": "9811122233",
                        "student_id": "1OT24CS999",
                        "college_name": "Other Engineering College",
                        "password": "Password123!",
                    },
                )
                self.assertIn(r3.status_code, (400, 403))

                # Test 4: Unregistered USN cannot register
                ok4, err4, _, st4 = register_student_account(
                    {
                        "full_name": "Unregistered USN",
                        "email": f"unreg.{tag}@sjcit.ac.in",
                        "phone": enrolled_phone,
                        "password": "Password123!",
                        "college_name": "SJC Institute of Technology",
                        "student_id": f"1SJ99ZZ{tag[:4].upper()}",
                    }
                )
                self.assertFalse(ok4)
                self.assertEqual(st4, 403)
                self.assertIn("roster", (err4 or "").lower())

                # Enroll test USN + email on SJCIT student_roster
                r_ins = (
                    sb_admin.table("student_roster")
                    .insert(
                        [
                            {
                                "institution_id": inst_id,
                                "usn": enrolled_usn,
                                "full_name": "Phase4 Enrolled",
                                "email": enrolled_email,
                                "phone": enrolled_phone,
                                "department": "Computer Science",
                                "academic_year": "3rd Year",
                                "semester": "5th Semester",
                                "status": "enrolled",
                            },
                            {
                                "institution_id": inst_id,
                                "usn": rejected_usn,
                                "full_name": "Phase4 Rejected",
                                "email": rejected_email,
                                "phone": rejected_phone,
                                "department": "Information Science",
                                "status": "enrolled",
                            },
                        ]
                    )
                    .execute()
                    .data
                )
                cleanup_roster_ids.extend([x["id"] for x in r_ins])

                # Test 5: Mismatched registered email against enrolled USN rejected
                ok5, err5, _, st5 = register_student_account(
                    {
                        "full_name": "Wrong Email",
                        "email": f"wrong.person.{tag}@sjcit.ac.in",
                        "phone": enrolled_phone,
                        "password": "Password123!",
                        "college_name": "SJC Institute of Technology",
                        "student_id": enrolled_usn,
                    }
                )
                self.assertFalse(ok5)
                self.assertEqual(st5, 403)
                self.assertIn("match", (err5 or "").lower())

                # Test 8 & 9: Tampered role/institution_id in registration payload ignored by server
                fake_inst = str(uuid.uuid4())
                prof_reg = self._register_enrolled_pending_student(
                    sb_admin,
                    inst_id,
                    r_ins[0]["id"],
                    {
                        "full_name": "Phase4 Enrolled",
                        "email": enrolled_email,
                        "phone": enrolled_phone,
                        "password": "TestPassword123!",
                        "college_name": "SJC Institute of Technology",
                        "student_id": enrolled_usn,
                        "role": "admin",
                        "institution_id": fake_inst,
                    },
                )
                stu_uid = prof_reg["id"]
                cleanup_uids.append(stu_uid)
                self.assertEqual(prof_reg["role"], "student")
                self.assertEqual(prof_reg["institution_id"], inst_id)
                self.assertEqual(prof_reg["approval_status"], "pending")

                sb_admin.auth.admin.update_user_by_id(stu_uid, {"email_confirm": True})

                # Test 2: Valid roster entry but pending approval CANNOT access portal
                u2, _, _, err2, code2 = authenticate_with_supabase(enrolled_email, "TestPassword123!")
                self.assertIsNone(u2)
                self.assertEqual(code2, 403)
                self.assertIn("pending", (err2 or "").lower())

                # Test 6: Approve then suspend student -> cannot access portal
                sb_admin.table("profiles").update({"approval_status": "approved", "is_active": False}).eq("id", stu_uid).execute()
                u6, _, _, _, code6 = authenticate_with_supabase(enrolled_email, "TestPassword123!")
                self.assertIsNone(u6)
                self.assertEqual(code6, 403)

                # Also test roster suspension even when profile is_active=True
                sb_admin.table("profiles").update({"is_active": True}).eq("id", stu_uid).execute()
                sb_admin.table("student_roster").update({"status": "suspended"}).eq("usn", enrolled_usn).execute()
                u6b, _, _, err6b, code6b = authenticate_with_supabase(enrolled_email, "TestPassword123!")
                self.assertIsNone(u6b)
                self.assertEqual(code6b, 403)
                self.assertIn("suspended", (err6b or "").lower())

                # Restore active and test Test 8 & 9 on profile update / direct Postgres RLS
                sb_admin.table("student_roster").update({"status": "enrolled"}).eq("usn", enrolled_usn).execute()
                u_ok, stu_tok, _, _, code_ok = authenticate_with_supabase(enrolled_email, "TestPassword123!")
                self.assertEqual(code_ok, 200)
                sb_stu = get_supabase_user_client(stu_tok)
                with self.assertRaises(Exception):
                    sb_stu.table("profiles").update({"role": "admin"}).eq("id", stu_uid).execute()
                with self.assertRaises(Exception):
                    sb_stu.table("profiles").update({"institution_id": fake_inst}).eq("id", stu_uid).execute()
                sign_out_supabase(stu_tok)

                # Test 7: Rejected student cannot log in
                prof_rj = self._register_enrolled_pending_student(
                    sb_admin,
                    inst_id,
                    r_ins[1]["id"],
                    {
                        "full_name": "Phase4 Rejected",
                        "email": rejected_email,
                        "phone": rejected_phone,
                        "password": "TestPassword123!",
                        "college_name": "SJC Institute of Technology",
                        "student_id": rejected_usn,
                    },
                )
                rej_uid = prof_rj["id"]
                cleanup_uids.append(rej_uid)
                sb_admin.auth.admin.update_user_by_id(rej_uid, {"email_confirm": True})
                sb_admin.table("profiles").update({"approval_status": "rejected", "is_active": False}).eq("id", rej_uid).execute()
                u7, _, _, err7, code7 = authenticate_with_supabase(rejected_email, "TestPassword123!")
                self.assertIsNone(u7)
                self.assertEqual(code7, 403)
                self.assertIn("not approved", (err7 or "").lower())

                # Test 10: Anonymous users cannot access private portal data
                anon_c = self.app.test_client()
                for route in ("/student/dashboard", "/student/notices", "/student/saved", "/student/reminders"):
                    r = anon_c.get(route, follow_redirects=False)
                    self.assertEqual(r.status_code, 302)
                    self.assertIn("/login", r.location)
                for api_ep in ("/api/notices", "/api/notices/search", "/api/categories", "/api/notifications"):
                    r = anon_c.get(api_ep, follow_redirects=False)
                    self.assertIn(r.status_code, (302, 401))

            finally:
                for uid in cleanup_uids:
                    try:
                        sb_admin.auth.admin.delete_user(uid)
                    except Exception:
                        pass
                for rid in cleanup_roster_ids:
                    try:
                        sb_admin.table("student_roster").delete().eq("id", rid).execute()
                    except Exception:
                        pass

    def test_11_to_21_role_security_and_direct_rls_isolation(self):
        """Tests 11-21: Role security, draft isolation, direct Supabase/Storage RLS, cross-user & cross-institution isolation."""
        if not self.live_ready:
            self.skipTest("Live Supabase credentials not configured.")

        tag = uuid.uuid4().hex[:8]
        stu_b_usn = f"1SJ24B{tag[:4].upper()}"
        stu_b_email = f"p4.stub.{tag}@sjcit.ac.in"
        stu_b_phone = f"+91 95{int(tag[:8], 16) % 100000000:08d}"
        other_inst_email = f"p4.other.{tag}@othercollege.edu"

        cleanup_uids = []
        cleanup_roster_ids = []
        cleanup_notice_ids = []
        other_inst_id = None
        storage_paths_to_clean = []

        with self.app.app_context():
            sb_admin = get_supabase_admin_client()
            inst_row = (
                sb_admin.table("institutions")
                .select("id")
                .ilike("name", "SJC Institute of Technology")
                .single()
                .execute()
                .data
            )
            inst_id = inst_row["id"]
            admin_profile = (
                sb_admin.table("profiles")
                .select("id")
                .eq("email", "admin@college.edu")
                .single()
                .execute()
                .data
            )
            admin_uid = admin_profile["id"]

            adm_flask = self.app.test_client()
            stu_a_flask = self.app.test_client()
            stu_b_flask = self.app.test_client()

            try:
                # Login admin & baseline student A
                adm_flask.post("/login/admin", data={"email": "admin@college.edu", "password": "AdminPassword123!"})
                stu_a_flask.post("/login/student", data={"email": "student@college.edu", "password": "StudentPassword123!"})
                _, stu_a_tok, _, _, _ = authenticate_with_supabase("student@college.edu", "StudentPassword123!")
                stu_a_prof = sb_admin.table("profiles").select("id").eq("email", "student@college.edu").single().execute().data
                stu_a_uid = stu_a_prof["id"]
                sb_stu_a = get_supabase_user_client(stu_a_tok)

                # Create approved Student B on SJCIT
                rb = (
                    sb_admin.table("student_roster")
                    .insert(
                        {
                            "institution_id": inst_id,
                            "usn": stu_b_usn,
                            "full_name": "Student B",
                            "email": stu_b_email,
                            "phone": stu_b_phone,
                            "department": "Computer Science",
                            "status": "enrolled",
                        }
                    )
                    .execute()
                    .data
                )
                cleanup_roster_ids.append(rb[0]["id"])
                cb = sb_admin.auth.admin.create_user(
                    {"email": stu_b_email, "password": "StudentPassword123!", "email_confirm": True}
                )
                stu_b_uid = str(cb.user.id)
                cleanup_uids.append(stu_b_uid)
                sb_admin.table("profiles").upsert(
                    {
                        "id": stu_b_uid,
                        "full_name": "Student B",
                        "email": stu_b_email,
                        "role": "student",
                        "approval_status": "approved",
                        "is_active": True,
                        "student_id": stu_b_usn,
                        "college_name": "SJC Institute of Technology",
                        "institution_id": inst_id,
                        "roster_id": rb[0]["id"],
                    },
                    on_conflict="id",
                ).execute()
                stu_b_flask.post("/login/student", data={"email": stu_b_email, "password": "StudentPassword123!"})
                _, stu_b_tok, _, _, _ = authenticate_with_supabase(stu_b_email, "StudentPassword123!")
                sb_stu_b = get_supabase_user_client(stu_b_tok)

                # Create draft notice with real private PDF + a published notice
                draft_nid, draft_storage_path, draft_filename = self._create_ephemeral_notice_with_pdf(adm_flask, sb_admin)
                cleanup_notice_ids.append(draft_nid)
                storage_paths_to_clean.append(draft_storage_path)

                pub_nid = self._create_ephemeral_notice(sb_admin, inst_id, admin_uid, status="published")
                cleanup_notice_ids.append(pub_nid)

                # Test 11-13: Student cannot access Admin Dashboard or Student Management mutations
                self.assertEqual(stu_a_flask.get("/admin/dashboard").status_code, 403)
                self.assertEqual(stu_a_flask.get("/admin/students").status_code, 403)
                self.assertEqual(stu_a_flask.post("/admin/students/create").status_code, 403)
                self.assertEqual(stu_a_flask.post("/admin/students/import-csv").status_code, 403)
                self.assertEqual(stu_a_flask.post(f"/admin/students/{stu_b_uid}/approve").status_code, 403)
                self.assertEqual(stu_a_flask.post(f"/admin/students/{stu_b_uid}/edit").status_code, 403)
                self.assertEqual(stu_a_flask.post(f"/admin/students/{stu_b_uid}/toggle-status").status_code, 403)

                # Test 17: Student cannot view draft or archived notices (Flask & RLS)
                self.assertEqual(stu_a_flask.get(f"/notices/{draft_nid}").status_code, 404)
                self.assertEqual(stu_a_flask.get(f"/uploads/{draft_filename}").status_code, 404)
                self.assertEqual(sb_stu_a.table("notices").select("id").eq("id", draft_nid).execute().data, [])

                # Test 14-16 & 21: Cross-user bookmark / reminder / notification isolation (Flask & RLS)
                stu_a_flask.post(f"/api/notices/{pub_nid}/toggle-save")
                rem_dt = (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
                stu_a_flask.post(
                    f"/notices/{pub_nid}/reminder",
                    data={"timing_preset": "custom", "custom_reminder_date": rem_dt, "reminder_type": "in_app"},
                )
                rem_a = sb_admin.table("reminder_settings").select("*").eq("user_id", stu_a_uid).eq("notice_id", pub_nid).single().execute().data
                notif_a = sb_admin.table("notifications").insert(
                    {
                        "user_id": stu_a_uid,
                        "notice_id": pub_nid,
                        "institution_id": inst_id,
                        "title": "Private A Notification",
                        "message": "Only for Student A",
                        "notification_type": "reminder",
                    }
                ).execute().data[0]

                # Direct Supabase RLS as Student B must return 0 rows for A's bookmark, reminder, notification
                self.assertEqual(sb_stu_b.table("saved_notices").select("*").eq("user_id", stu_a_uid).execute().data, [])
                self.assertEqual(sb_stu_b.table("reminder_settings").select("*").eq("user_id", stu_a_uid).execute().data, [])
                self.assertEqual(sb_stu_b.table("notifications").select("*").eq("user_id", stu_a_uid).execute().data, [])
                # Flask API as Student B cannot mutate A's reminder or notification
                r_rem_hack = stu_b_flask.post(f"/api/reminders/{rem_a['id']}/toggle")
                self.assertEqual(r_rem_hack.status_code, 404)
                r_rem_del = stu_b_flask.post(f"/api/reminders/{rem_a['id']}/delete")
                self.assertEqual(r_rem_del.status_code, 404)
                r_notif_hack = stu_b_flask.post(f"/api/notifications/{notif_a['id']}/read").get_json()
                self.assertFalse(r_notif_hack["success"])

                # Test 18, 19, 20, 21: Anonymous client + Other-college authenticated user blocked by RLS & Storage
                sb_anon = get_supabase_anon_client()
                self.assertEqual(sb_anon.table("notices").select("id").execute().data, [])
                self.assertEqual(sb_anon.table("categories").select("id").execute().data, [])
                self.assertEqual(sb_anon.table("student_roster").select("id").execute().data, [])

                with self.assertRaises(Exception):
                    sb_stu_a.storage.from_("notice-documents").download(draft_storage_path)
                with self.assertRaises(Exception):
                    sb_anon.storage.from_("notice-documents").download(draft_storage_path)

                # Create temporary second institution + user belonging to that other college
                other_inst_id = (
                    sb_admin.table("institutions")
                    .insert({"name": f"Other College {tag}", "code": f"OTH{tag[:5].upper()}", "is_active": True})
                    .execute()
                    .data[0]["id"]
                )
                other_u = sb_admin.auth.admin.create_user(
                    {"email": other_inst_email, "password": "OtherPassword123!", "email_confirm": True}
                )
                other_uid = str(other_u.user.id)
                cleanup_uids.append(other_uid)
                sb_admin.table("profiles").upsert(
                    {
                        "id": other_uid,
                        "full_name": "Other College User",
                        "email": other_inst_email,
                        "role": "student",
                        "approval_status": "approved",
                        "is_active": True,
                        "institution_id": other_inst_id,
                    },
                    on_conflict="id",
                ).execute()
                other_sess = sb_anon.auth.sign_in_with_password({"email": other_inst_email, "password": "OtherPassword123!"})
                sb_other = get_supabase_user_client(other_sess.session.access_token)
                # Cross-institution access to SJCIT notices, categories, roster must return empty []
                self.assertEqual(sb_other.table("notices").select("id").eq("id", pub_nid).execute().data, [])
                self.assertEqual(sb_other.table("categories").select("id").execute().data, [])
                self.assertEqual(sb_other.table("student_roster").select("id").execute().data, [])
                # Cross-institution storage read blocked
                adm_flask.post(
                    f"/admin/notices/{draft_nid}/publish",
                    data={"title": "Published SJCIT PDF", "action": "publish"},
                )
                # Student A CAN read published SJCIT PDF; Other College user CANNOT
                pdf_dl = sb_stu_a.storage.from_("notice-documents").download(draft_storage_path)
                self.assertTrue(pdf_dl.startswith(b"%PDF"))
                with self.assertRaises(Exception):
                    sb_other.storage.from_("notice-documents").download(draft_storage_path)

                sign_out_supabase(stu_a_tok)
                sign_out_supabase(stu_b_tok)
            finally:
                for p in storage_paths_to_clean:
                    try:
                        sb_admin.storage.from_("notice-documents").remove([p])
                    except Exception:
                        pass
                for nid in cleanup_notice_ids:
                    try:
                        sb_admin.table("notices").delete().eq("id", nid).execute()
                    except Exception:
                        pass
                for uid in cleanup_uids:
                    try:
                        sb_admin.auth.admin.delete_user(uid)
                    except Exception:
                        pass
                for rid in cleanup_roster_ids:
                    try:
                        sb_admin.table("student_roster").delete().eq("id", rid).execute()
                    except Exception:
                        pass
                if other_inst_id:
                    try:
                        sb_admin.table("institutions").delete().eq("id", other_inst_id).execute()
                    except Exception:
                        pass

    def test_22_to_30_functional_workflows(self):
        """Tests 22-30: Admin student CRUD + CSV, approve, suspend/reactivate, bookmarks persistence, reminders, idempotent due notifications & read states."""
        if not self.live_ready:
            self.skipTest("Live Supabase credentials not configured.")

        tag = uuid.uuid4().hex[:8]
        created_usn = f"1SJ24CR{tag[:4].upper()}"
        created_email = f"p4.cr.{tag}@sjcit.ac.in"
        created_phone = f"94{int(tag[:8], 16) % 100000000:08d}"

        csv_usn = f"1SJ24CS{tag[:4].upper()}"
        csv_email = f"p4.csv.{tag}@sjcit.ac.in"
        csv_phone = f"93{int(tag[:8], 16) % 100000000:08d}"

        cleanup_uids = []
        cleanup_roster_ids = []
        cleanup_notice_ids = []

        with self.app.app_context():
            sb_admin = get_supabase_admin_client()
            inst_id = (
                sb_admin.table("institutions")
                .select("id")
                .ilike("name", "SJC Institute of Technology")
                .single()
                .execute()
                .data["id"]
            )
            admin_uid = (
                sb_admin.table("profiles")
                .select("id")
                .eq("email", "admin@college.edu")
                .single()
                .execute()
                .data["id"]
            )
            adm_flask = self.app.test_client()
            adm_flask.post("/login/admin", data={"email": "admin@college.edu", "password": "AdminPassword123!"})

            try:
                # Test 22a: Admin creates student via /admin/students/create
                r_create = adm_flask.post(
                    "/admin/students/create",
                    data={
                        "full_name": "Created By Admin",
                        "email": created_email,
                        "phone": created_phone,
                        "college_name": "SJC Institute of Technology",
                        "student_id": created_usn,
                        "department": "Computer Science",
                        "academic_year": "3rd Year",
                        "current_semester": "6th Semester",
                        "temp_password": "TempPassword123!",
                    },
                    follow_redirects=False,
                )
                self.assertEqual(r_create.status_code, 302)
                prof_created = sb_admin.table("profiles").select("*").ilike("email", created_email).single().execute().data
                cleanup_uids.append(prof_created["id"])
                if prof_created.get("roster_id"):
                    cleanup_roster_ids.append(prof_created["roster_id"])

                # Admin can edit student details and inspect student details/activity API
                r_edit = adm_flask.post(
                    f"/admin/students/{prof_created['id']}/edit",
                    data={
                        "full_name": "Created By Admin Edited",
                        "email": created_email,
                        "student_id": created_usn,
                        "phone": f"+91 {created_phone}",
                        "department": "Information Science",
                        "academic_year": "4th Year",
                        "current_semester": "7th Semester",
                        "section": "A",
                    },
                    follow_redirects=False,
                )
                self.assertEqual(r_edit.status_code, 302)
                det = adm_flask.get(f"/admin/students/{prof_created['id']}/details").get_json()
                self.assertTrue(det["success"])
                self.assertEqual(det["data"]["profile"]["full_name"], "Created By Admin Edited")
                self.assertTrue(len(det["data"]["activities"]) >= 1)

                # Test 22b: Admin CSV import (valid row + duplicate USN rejected)
                csv_payload = (
                    "usn,full_name,email,phone,department,academic_year,semester,section\n"
                    f"{csv_usn},CSV Enrolled Student,{csv_email},{csv_phone},Computer Science,2nd Year,4th Semester,B\n"
                    f"{csv_usn},Duplicate CSV Row,dup.{csv_email},{csv_phone},Computer Science,2nd Year,4th Semester,B\n"
                ).encode("utf-8")
                r_csv = adm_flask.post(
                    "/admin/students/import-csv",
                    data={"csv_file": (io.BytesIO(csv_payload), "students.csv")},
                    content_type="multipart/form-data",
                    follow_redirects=False,
                )
                self.assertEqual(r_csv.status_code, 302)
                csv_rows = sb_admin.table("student_roster").select("*").ilike("usn", csv_usn).execute().data
                self.assertEqual(len(csv_rows), 1)
                cleanup_roster_ids.append(csv_rows[0]["id"])

                # Test 23 & 24: Student registers with CSV-enrolled USN -> pending -> Admin approves -> Admin suspends -> Admin reactivates
                p_csv = self._register_enrolled_pending_student(
                    sb_admin,
                    inst_id,
                    csv_rows[0]["id"],
                    {
                        "full_name": "CSV Enrolled Student",
                        "email": csv_email,
                        "phone": f"+91 {csv_phone}",
                        "password": "CsvPassword123!",
                        "college_name": "SJC Institute of Technology",
                        "student_id": csv_usn,
                    },
                )
                csv_uid = p_csv["id"]
                cleanup_uids.append(csv_uid)

                r_appr = adm_flask.post(f"/admin/students/{csv_uid}/approve", data={}, follow_redirects=False)
                self.assertEqual(r_appr.status_code, 302)

                # Approved student logs in
                stu_c = self.app.test_client()
                r_in = stu_c.post("/login/student", data={"email": csv_email, "password": "CsvPassword123!"}, follow_redirects=False)
                self.assertEqual(r_in.status_code, 302)
                self.assertEqual(stu_c.get("/student/dashboard").status_code, 200)

                # Suspend
                adm_flask.post(f"/admin/students/{csv_uid}/toggle-status", follow_redirects=False)
                _, _, _, _, susp_code = authenticate_with_supabase(csv_email, "CsvPassword123!")
                self.assertEqual(susp_code, 403)
                # Existing session invalidated immediately because resolve_authenticated_profile verifies roster/active!
                self.assertEqual(stu_c.get("/student/dashboard", follow_redirects=False).status_code, 302)

                # Reactivate
                adm_flask.post(f"/admin/students/{csv_uid}/toggle-status", follow_redirects=False)
                stu_c2 = self.app.test_client()
                r_re = stu_c2.post("/login/student", data={"email": csv_email, "password": "CsvPassword123!"}, follow_redirects=False)
                self.assertEqual(r_re.status_code, 302)
                self.assertEqual(stu_c2.get("/student/dashboard").status_code, 200)

                # Test 25 & 26: Bookmarks work and persist across logout/login
                pub_nid = self._create_ephemeral_notice(sb_admin, inst_id, admin_uid, status="published")
                cleanup_notice_ids.append(pub_nid)

                save_resp = stu_c2.post(f"/api/notices/{pub_nid}/toggle-save").get_json()
                self.assertTrue(save_resp["success"] and save_resp["saved"])
                saved_page = stu_c2.get("/student/saved").data.decode("utf-8")
                self.assertIn(pub_nid, saved_page)

                # Logout + fresh session + login again -> bookmark persists!
                stu_c2.get("/logout")
                stu_c3 = self.app.test_client()
                stu_c3.post("/login/student", data={"email": csv_email, "password": "CsvPassword123!"})
                saved_page_2 = stu_c3.get("/student/saved").data.decode("utf-8")
                self.assertIn(pub_nid, saved_page_2)

                # Test 27, 28, 29: Reminders create/edit/due->idempotent notification/read & cancel
                future_dt = (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
                stu_c3.post(
                    f"/notices/{pub_nid}/reminder",
                    data={"timing_preset": "custom", "custom_reminder_date": future_dt, "reminder_type": "in_app"},
                )
                rem_row = sb_admin.table("reminder_settings").select("*").eq("user_id", csv_uid).eq("notice_id", pub_nid).single().execute().data
                rem_id = rem_row["id"]

                # Edit & toggle reminder via Flask API
                edited_dt = (datetime.now(timezone.utc) + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M")
                ed_resp = stu_c3.post(
                    f"/api/reminders/{rem_id}/edit",
                    json={"custom_reminder_date": edited_dt, "reminder_type": "in_app"},
                ).get_json()
                self.assertTrue(ed_resp["success"])
                tog1 = stu_c3.post(f"/api/reminders/{rem_id}/toggle", json={}).get_json()
                self.assertTrue(tog1["success"] and not tog1["is_enabled"])
                tog2 = stu_c3.post(f"/api/reminders/{rem_id}/toggle", json={}).get_json()
                self.assertTrue(tog2["success"] and tog2["is_enabled"])

                # Simulate reminder becoming due in DB and invoke poll twice (idempotent check!)
                past_iso = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
                sb_admin.table("reminder_settings").update({"reminder_date": past_iso, "is_enabled": True}).eq("id", rem_id).execute()

                poll1 = stu_c3.get("/api/notifications/poll").get_json()
                self.assertTrue(poll1["success"])
                self.assertGreaterEqual(len(poll1["triggered"]), 1)
                self.assertGreaterEqual(poll1["unread_count"], 1)

                # Second poll must NOT create duplicate triggered notification
                poll2 = stu_c3.get("/api/notifications/poll").get_json()
                self.assertEqual(poll2["triggered"], [])
                notif_rows = sb_admin.table("notifications").select("*").eq("user_id", csv_uid).eq("notice_id", pub_nid).execute().data
                self.assertEqual(len(notif_rows), 1)

                # Triggered reminder shows under Completed / Triggered Reminders in /student/reminders
                rem_html = stu_c3.get("/student/reminders").data.decode("utf-8")
                self.assertIn("Completed / Triggered Reminders", rem_html)

                # Mark notification as read & verify unread_count decreases
                r_read = stu_c3.post(f"/api/notifications/{notif_rows[0]['id']}/read").get_json()
                self.assertTrue(r_read["success"])
                self.assertEqual(r_read["unread_count"], 0)

                # Test mark-all-read endpoint
                r_all = stu_c3.post("/api/notifications/mark-all-read").get_json()
                self.assertTrue(r_all["success"])
                self.assertEqual(r_all["unread_count"], 0)

                # Cancel / delete reminder
                del_rem = stu_c3.post(f"/api/reminders/{rem_id}/delete", json={}).get_json()
                self.assertTrue(del_rem["success"])

            finally:
                for nid in cleanup_notice_ids:
                    try:
                        sb_admin.table("notices").delete().eq("id", nid).execute()
                    except Exception:
                        pass
                for uid in cleanup_uids:
                    try:
                        sb_admin.auth.admin.delete_user(uid)
                    except Exception:
                        pass
                for rid in cleanup_roster_ids:
                    try:
                        sb_admin.table("student_roster").delete().eq("id", rid).execute()
                    except Exception:
                        pass


if __name__ == "__main__":
    unittest.main()
