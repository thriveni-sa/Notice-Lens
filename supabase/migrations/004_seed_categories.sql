-- =============================================================================
-- NoticeLens – Supabase Migration 004: Baseline Institutional Categories Seed
-- =============================================================================

INSERT INTO public.categories (category_name, description)
VALUES
    ('Examinations', 'Semester examination schedules, hall tickets, revaluation, timetables, and grading circulars.'),
    ('Workshops', 'Hands-on technical workshops, training bootcamps, and faculty development.'),
    ('Internships', 'Summer internship opportunities, research fellowships, and stipends.'),
    ('Hackathons', 'Coding competitions, hackathons, ideathons, and innovation challenges.'),
    ('College Events', 'Cultural fests, sports tournaments, athletics, and annual day celebrations.'),
    ('Placements', 'Campus placement drives, corporate recruitment, and salary packages.'),
    ('Scholarships', 'Merit-based scholarships, financial aid, and fee concessions.'),
    ('Academic Announcements', 'Syllabus updates, attendance requirements, holiday lists, and official circulars.'),
    ('Other', 'General institutional circulars and miscellaneous notices.')
ON CONFLICT (category_name) DO UPDATE
SET description = EXCLUDED.description;
