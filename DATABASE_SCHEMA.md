# EduBot – Database Schema Design

## Design Decisions

1. **Schedule-based architecture** — A teacher can teach many groups; a group can run on
   many schedules. There is no direct teacher→group foreign key. Relations are mediated
   via `schedules`.

2. **Branch-aware geofence** — Every branch stores lat/lng/radius. Both teacher check-in
   and student check-in are validated against the branch attached to the active schedule.

3. **LessonSession separates plan from reality** — A `Schedule` is the *plan* (recurring).
   A `LessonSession` is the *fact* (what actually happened on a given date).

4. **Parent→Student is many-to-many** — One parent can watch multiple children; one child
   can have multiple guardians.

5. **Soft-delete via `is_active`** — Users and groups are never hard-deleted.

---

## Entity Relationship Overview

```
User (telegram_id, role, status)
  ├── Teacher ──────────────────────── Schedule (group, branch, weekday, time)
  ├── Student ──┬── StudentGroup ──── Group ─── Schedule
  │             └── ParentStudent
  └── Parent ───┘

Branch (lat, lng, radius)
  └── Schedule → LessonSession
                     └── Attendance
                     └── LessonRating

Payment (student, amount, due_date, status)
```

---

## Tables

### users
| column | type | notes |
|--------|------|-------|
| id | BIGINT PK | Telegram user id |
| telegram_id | BIGINT UNIQUE | same as id, kept for clarity |
| username | VARCHAR(64) | nullable |
| first_name | VARCHAR(64) | |
| last_name | VARCHAR(64) | |
| phone | VARCHAR(20) | from contact share |
| role | ENUM(admin,teacher,student,parent) | |
| status | ENUM(pending,active,rejected,blocked) | default pending |
| language_code | VARCHAR(8) | e.g. 'uz','ru','en' |
| created_at | TIMESTAMPTZ | |
| updated_at | TIMESTAMPTZ | |

### branches
| column | type | notes |
|--------|------|-------|
| id | SERIAL PK | |
| name | VARCHAR(128) | |
| address | TEXT | |
| latitude | DOUBLE PRECISION | |
| longitude | DOUBLE PRECISION | |
| radius_meters | INTEGER | default 100 |
| is_active | BOOLEAN | default true |
| created_at | TIMESTAMPTZ | |

### groups
| column | type | notes |
|--------|------|-------|
| id | SERIAL PK | |
| name | VARCHAR(128) | e.g. "English A1" |
| branch_id | FK → branches | |
| is_active | BOOLEAN | default true |
| created_at | TIMESTAMPTZ | |

### schedules
| column | type | notes |
|--------|------|-------|
| id | SERIAL PK | |
| group_id | FK → groups | |
| branch_id | FK → branches | |
| teacher_id | FK → users (role=teacher) | |
| weekday | SMALLINT | 0=Mon … 6=Sun |
| start_time | TIME | |
| end_time | TIME | |
| is_active | BOOLEAN | default true |
| created_at | TIMESTAMPTZ | |

### student_groups
| column | type | notes |
|--------|------|-------|
| id | SERIAL PK | |
| student_id | FK → users | |
| group_id | FK → groups | |
| enrolled_at | DATE | |
| is_active | BOOLEAN | default true |
UNIQUE(student_id, group_id)

### parent_students
| column | type | notes |
|--------|------|-------|
| id | SERIAL PK | |
| parent_id | FK → users (role=parent) | |
| student_id | FK → users (role=student) | |
UNIQUE(parent_id, student_id)

### lesson_sessions
| column | type | notes |
|--------|------|-------|
| id | SERIAL PK | |
| schedule_id | FK → schedules | |
| lesson_date | DATE | |
| actual_start_time | TIMESTAMPTZ | nullable |
| actual_end_time | TIMESTAMPTZ | nullable |
| status | ENUM(pending,started,completed,late_started,cancelled) | default pending |
| teacher_lat | DOUBLE PRECISION | nullable |
| teacher_lng | DOUBLE PRECISION | nullable |
| notes | TEXT | nullable |
| created_at | TIMESTAMPTZ | |
UNIQUE(schedule_id, lesson_date)

### attendances
| column | type | notes |
|--------|------|-------|
| id | SERIAL PK | |
| lesson_session_id | FK → lesson_sessions | |
| student_id | FK → users | |
| status | ENUM(present,absent,late,excused) | default absent |
| check_in_time | TIMESTAMPTZ | nullable |
| student_lat | DOUBLE PRECISION | nullable |
| student_lng | DOUBLE PRECISION | nullable |
| location_valid | BOOLEAN | nullable |
| marked_by | FK → users | nullable (if teacher adjusted) |
| created_at | TIMESTAMPTZ | |
UNIQUE(lesson_session_id, student_id)

### location_attempts
| column | type | notes |
|--------|------|-------|
| id | SERIAL PK | |
| user_id | FK → users | |
| lesson_session_id | FK → lesson_sessions | nullable |
| latitude | DOUBLE PRECISION | |
| longitude | DOUBLE PRECISION | |
| is_valid | BOOLEAN | |
| distance_meters | DOUBLE PRECISION | |
| attempted_at | TIMESTAMPTZ | |

### lesson_ratings
| column | type | notes |
|--------|------|-------|
| id | SERIAL PK | |
| lesson_session_id | FK → lesson_sessions | |
| student_id | FK → users | |
| rating | SMALLINT | 1-5 |
| comment | TEXT | nullable |
| created_at | TIMESTAMPTZ | |
UNIQUE(lesson_session_id, student_id)

### payments
| column | type | notes |
|--------|------|-------|
| id | SERIAL PK | |
| student_id | FK → users | |
| group_id | FK → groups | nullable |
| amount | NUMERIC(12,2) | |
| currency | VARCHAR(8) | default 'UZS' |
| due_date | DATE | |
| paid_at | TIMESTAMPTZ | nullable |
| status | ENUM(pending,paid,overdue,cancelled) | default pending |
| description | TEXT | nullable |
| created_at | TIMESTAMPTZ | |

### bot_settings
| column | type | notes |
|--------|------|-------|
| key | VARCHAR(64) PK | |
| value | TEXT | |
| updated_at | TIMESTAMPTZ | |
