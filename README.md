# EduBot — Premium Education Center Telegram Bot

A production-ready Telegram bot for education centers featuring real-time location
verification, attendance tracking, parent notifications, payment reminders,
lesson ratings, and monthly Excel reports.

---

## Architecture

```
edubot/
├── main.py                     # Entry point — wires everything together
├── requirements.txt
├── .env.example
├── alembic/                    # Database migrations
│   └── env.py
│
├── config/
│   ├── __init__.py
│   └── settings.py             # Pydantic Settings — all env vars typed
│
├── database/
│   ├── engine.py               # SQLAlchemy async engine + session factory
│   ├── models/
│   │   └── __init__.py         # ALL ORM models (User, Branch, Group, Schedule,
│   │                           #   LessonSession, Attendance, Payment, Rating…)
│   └── repositories/
│       ├── __init__.py
│       ├── user_repo.py
│       ├── schedule_repo.py    # ScheduleRepository + LessonSessionRepository
│       ├── attendance_repo.py  # AttendanceRepository + PaymentRepository + RatingRepository
│       └── branch_repo.py     # BranchRepository + GroupRepository
│
├── services/
│   ├── __init__.py
│   ├── lesson_service.py       # Core business logic: start/end lesson, student check-in
│   └── report_service.py       # Monthly Excel export via openpyxl
│
├── bot/
│   ├── states.py               # ALL FSM StatesGroups
│   ├── utils.py                # notify_admins helper
│   ├── handlers/
│   │   ├── __init__.py
│   │   ├── registration.py     # /start + full registration FSM
│   │   ├── admin.py            # Full admin panel
│   │   ├── teacher.py          # Teacher lesson flow
│   │   ├── student.py          # Student check-in + ratings
│   │   ├── parent.py           # Parent read-only views
│   │   └── common.py           # /cancel, /menu, fallback
│   ├── keyboards/
│   │   ├── main_menus.py       # Reply keyboards per role
│   │   └── inline_kb.py        # All inline keyboards
│   └── middlewares/
│       └── role_middleware.py  # UserMiddleware (injects db_user) + RoleFilter
│
├── scheduler/
│   └── jobs.py                 # APScheduler: session seed, reminders, payment checks
│
└── utils/
    ├── __init__.py
    ├── geofence.py             # Haversine distance + GeofenceResult
    ├── time_utils.py           # Timezone-aware helpers
    └── notifications.py        # All user-facing message builders
```

---

## Database Schema Summary

| Table | Purpose |
|-------|---------|
| `users` | Single table for all roles (admin/teacher/student/parent) |
| `branches` | Physical locations with lat/lng/radius for geofencing |
| `groups` | Class groups linked to a branch |
| `schedules` | Recurring lesson plan (teacher + group + branch + weekday + time) |
| `student_groups` | M2M: student ↔ group enrollment |
| `parent_students` | M2M: parent ↔ student linkage |
| `lesson_sessions` | Actual lesson fact per schedule per date |
| `attendances` | Per-student per-session attendance record |
| `location_attempts` | Full audit log of all geo-check events |
| `lesson_ratings` | Post-lesson 1–5 star ratings from students |
| `payments` | Payment records with due dates and status |
| `bot_settings` | Key-value runtime config for admins |

---

## Quick Start

```bash
# 1. Clone and set up environment
cp .env.example .env
# Edit .env with your BOT_TOKEN, DATABASE_URL, ADMIN_TELEGRAM_IDS

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run database migrations
alembic upgrade head

# 4. Start the bot
python main.py
```

---

## Key Business Rules Implemented

### Schedule-based architecture
A teacher can have **many schedules**. Each schedule links one teacher to one group
at a specific branch on a specific weekday/time. There is no direct teacher→group
foreign key — all relationships go through `Schedule`.

### Geofence validation
Uses the **Haversine formula** for accurate spherical distance calculation.
Both teacher lesson-start and student check-in are blocked if the user is outside
the branch radius. All attempts (valid and failed) are logged to `location_attempts`.

### Lesson flow
```
Teacher: "Start lesson" → pick schedule → send location → validate geofence
  → create LessonSession (started) → pre-create absent attendance for all students
  → notify students + parents

Student: "Keldim" → send location → validate geofence → find active session
  → upsert attendance (present/late based on 10min grace window) → notify parents

Teacher: "End lesson" → pick session → mark completed → send rating request to students
```

### Attendance statuses
- `present` — checked in within grace period
- `late` — checked in after 10-minute grace window
- `absent` — default; not overridden by check-in
- `excused` — set manually by teacher

### Scheduler jobs
| Job | Schedule | Purpose |
|-----|----------|---------|
| `seed_today_sessions` | 07:55 daily | Pre-creates pending LessonSession rows |
| `morning_reminder` | 09:00 daily | Notifies all parties of today's lessons |
| `pre_lesson_reminder` | Every 5 min | Sends 30-min warning (time-window check) |
| `payment_reminders` | 10:00 daily | Sends payment alerts for 5/2/0 days before due |

---

## Production Recommendations

1. **FSM Storage** — Replace `MemoryStorage` with `RedisStorage` for multi-instance:
   ```python
   from aiogram.fsm.storage.redis import RedisStorage
   storage = RedisStorage.from_url("redis://localhost:6379/0")
   ```

2. **Migrations** — Use Alembic exclusively; never use `init_db()` in production.

3. **Webhook mode** — Use `dp.start_webhook()` with nginx for high-traffic deployments.

4. **Connection pooling** — Tune `pool_size` and `max_overflow` in `engine.py` based on load.

5. **Translations** — Extract all strings from `utils/notifications.py` and
   `bot/handlers/` into a `i18n` layer (e.g., `babel` + `fluent`).

6. **Error monitoring** — Integrate Sentry:
   ```python
   import sentry_sdk
   sentry_sdk.init(dsn="YOUR_DSN")
   ```
