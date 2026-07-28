# Member 1 Database Schema Implementation

## Plan Steps

### Step 1: Create `backend/models/member1_models.py`
- [x] Create `User` model → table `users`
  - id (UUID String(36), PK)
  - email (unique, not null, indexed)
  - hashed_password (not null)
  - full_name (not null)
  - role (ENUM: DONOR, RECEIVER, ADMIN)
  - is_active (Boolean, default True)
  - created_at, updated_at (TimestampMixin)

- [x] Create `FoodDonation` model → table `food_donations`
  - id (UUID String(36), PK)
  - donor_id (FK → users.id)
  - food_name, description, quantity, food_type
  - prepared_time, expiry_time
  - location, latitude, longitude
  - status
  - created_at, updated_at

- [x] Create `Receiver` model → table `receivers`
  - id (UUID String(36), PK)
  - user_id (FK → users.id, unique)
  - organization_name, contact_number, address
  - latitude, longitude
  - created_at

- [x] Create `Match` model → table `matches`
  - id (UUID String(36), PK)
  - donation_id (FK → food_donations.id)
  - receiver_id (FK → receivers.id)
  - distance_km, match_score
  - status
  - created_at

- [x] Create `Notification` model → table `notifications`
  - id (UUID String(36), PK)
  - user_id (FK → users.id)
  - title, message
  - notification_type
  - is_read (Boolean, default False)
  - created_at

- [x] Create `AgentLog` model → table `agent_logs`
  - id (UUID String(36), PK)
  - agent_name, action
  - input_data (JSON), output_data (JSON)
  - status
  - created_at

### Step 2: Update `backend/models/__init__.py`
- [x] Import and re-export all 6 new models

### Step 3: Replace `backend/alembic/versions/0001_initial_schema.py`
- [x] Create PostgreSQL ENUMs with IF NOT EXISTS
- [x] Create all 6 tables with proper columns, FKs, constraints, indexes
- [x] Add downgrade() to drop tables and ENUMs

### Step 4: Run migration and verify
- [ ] `alembic upgrade head`
- [ ] Verify with psql: `\dt` on rescuenet_ai

