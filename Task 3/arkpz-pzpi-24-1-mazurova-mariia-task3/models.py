from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class UserAccount(Base):
    __tablename__ = "user_account"
    __table_args__ = (
        CheckConstraint(
            "user_role IN ('athlete', 'trainer', 'admin')",
            name="ck_user_account_role",
        ),
        CheckConstraint(
            "locale IN ('uk-UA', 'en-US')",
            name="ck_user_account_locale",
        ),
        CheckConstraint(
            "weight_unit IN ('kg', 'lbs')",
            name="ck_user_account_weight_unit",
        ),
    )

    user_account_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    user_role: Mapped[str] = mapped_column(
        String(20), nullable=False, default="athlete"
    )
    locale: Mapped[str] = mapped_column(
        String(10), nullable=False, default="uk-UA"
    )
    weight_unit: Mapped[str] = mapped_column(
        String(5), nullable=False, default="kg"
    )
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="UTC"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    gdpr_consent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    devices: Mapped[list["Device"]] = relationship(
        back_populates="owner", cascade="all, delete-orphan"
    )
    workouts: Mapped[list["Workout"]] = relationship(
        back_populates="athlete", cascade="all, delete-orphan"
    )
    created_plans: Mapped[list["TrainingPlan"]] = relationship(
        back_populates="trainer",
        foreign_keys="TrainingPlan.trainer_id",
        cascade="all, delete-orphan",
    )
    assigned_plans: Mapped[list["TrainingPlan"]] = relationship(
        back_populates="athlete",
        foreign_keys="TrainingPlan.athlete_id",
        cascade="all, delete-orphan",
    )


class Device(Base):
    __tablename__ = "device"
    __table_args__ = (
        CheckConstraint("sampling_rate_hz > 0", name="ck_device_sampling_rate"),
    )

    device_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    user_account_id: Mapped[int] = mapped_column(
        ForeignKey("user_account.user_account_id", ondelete="CASCADE"),
        nullable=False,
    )
    device_uid: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False
    )
    api_key_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    sampling_rate_hz: Mapped[int] = mapped_column(
        Integer, nullable=False, default=50
    )
    offset_ax: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    offset_ay: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    offset_az: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    offset_gx: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    offset_gy: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    offset_gz: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )

    owner: Mapped["UserAccount"] = relationship(back_populates="devices")
    workouts: Mapped[list["Workout"]] = relationship(back_populates="device")


class Exercise(Base):
    __tablename__ = "exercise"

    exercise_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    name_uk: Mapped[str] = mapped_column(
        String(150), unique=True, nullable=False
    )
    name_en: Mapped[str] = mapped_column(
        String(150), unique=True, nullable=False
    )
    muscle_group: Mapped[str] = mapped_column(String(100), nullable=False)
    movement_type: Mapped[str] = mapped_column(String(50), nullable=False)

    exercise_sets: Mapped[list["ExerciseSet"]] = relationship(
        back_populates="exercise"
    )


class TrainingPlan(Base):
    __tablename__ = "training_plan"
    __table_args__ = (
        CheckConstraint(
            "trainer_id <> athlete_id", name="ck_training_plan_diff_users"
        ),
        CheckConstraint(
            "end_date IS NULL OR end_date >= start_date",
            name="ck_training_plan_dates",
        ),
        CheckConstraint(
            "status IN ('draft', 'active', 'completed', 'archived')",
            name="ck_training_plan_status",
        ),
    )

    training_plan_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    trainer_id: Mapped[int] = mapped_column(
        ForeignKey("user_account.user_account_id", ondelete="CASCADE"),
        nullable=False,
    )
    athlete_id: Mapped[int] = mapped_column(
        ForeignKey("user_account.user_account_id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active"
    )

    trainer: Mapped["UserAccount"] = relationship(
        back_populates="created_plans", foreign_keys=[trainer_id]
    )
    athlete: Mapped["UserAccount"] = relationship(
        back_populates="assigned_plans", foreign_keys=[athlete_id]
    )
    workouts: Mapped[list["Workout"]] = relationship(
        back_populates="training_plan"
    )


class Workout(Base):
    __tablename__ = "workout"
    __table_args__ = (
        CheckConstraint(
            "ended_at_utc IS NULL OR ended_at_utc >= started_at_utc",
            name="ck_workout_time_range",
        ),
        CheckConstraint(
            "status IN ('in_progress', 'completed', 'cancelled')",
            name="ck_workout_status",
        ),
    )

    workout_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    athlete_id: Mapped[int] = mapped_column(
        ForeignKey("user_account.user_account_id", ondelete="CASCADE"),
        nullable=False,
    )
    training_plan_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("training_plan.training_plan_id", ondelete="SET NULL"),
        nullable=True,
    )
    device_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("device.device_id", ondelete="SET NULL"),
        nullable=True,
    )
    started_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    ended_at_utc: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="in_progress"
    )
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    athlete: Mapped["UserAccount"] = relationship(back_populates="workouts")
    training_plan: Mapped[Optional["TrainingPlan"]] = relationship(
        back_populates="workouts"
    )
    device: Mapped[Optional["Device"]] = relationship(back_populates="workouts")
    exercise_sets: Mapped[list["ExerciseSet"]] = relationship(
        back_populates="workout", cascade="all, delete-orphan"
    )
    explanations: Mapped[list["LlmExplanation"]] = relationship(
        back_populates="workout",
        foreign_keys="LlmExplanation.workout_id",
        cascade="all, delete-orphan",
    )


Index(
    "idx_workout_athlete_started",
    Workout.athlete_id,
    Workout.started_at_utc.desc(),
)


class ExerciseSet(Base):
    __tablename__ = "exercise_set"
    __table_args__ = (
        CheckConstraint("set_order > 0", name="ck_exercise_set_order"),
        CheckConstraint("weight_kg >= 0", name="ck_exercise_set_weight"),
        CheckConstraint("reps_count >= 0", name="ck_exercise_set_reps"),
        CheckConstraint("tonnage_kg >= 0", name="ck_exercise_set_tonnage"),
        CheckConstraint(
            "corrected_reps IS NULL OR corrected_reps >= 0",
            name="ck_exercise_set_corrected_reps",
        ),
        CheckConstraint(
            "corrected_weight_kg IS NULL OR corrected_weight_kg >= 0",
            name="ck_exercise_set_corrected_weight",
        ),
    )

    exercise_set_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    workout_id: Mapped[int] = mapped_column(
        ForeignKey("workout.workout_id", ondelete="CASCADE"),
        nullable=False,
    )
    exercise_id: Mapped[int] = mapped_column(
        ForeignKey("exercise.exercise_id", ondelete="RESTRICT"),
        nullable=False,
    )
    set_order: Mapped[int] = mapped_column(Integer, nullable=False)
    weight_kg: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    reps_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_tempo_sec: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    amplitude_stability: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True
    )
    technique_deviation: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True
    )
    tonnage_kg: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_corrected: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    corrected_reps: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True
    )
    corrected_weight_kg: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True
    )

    workout: Mapped["Workout"] = relationship(back_populates="exercise_sets")
    exercise: Mapped["Exercise"] = relationship(back_populates="exercise_sets")
    imu_samples: Mapped[list["ImuSample"]] = relationship(
        back_populates="exercise_set", cascade="all, delete-orphan"
    )


Index(
    "idx_exercise_set_workout",
    ExerciseSet.workout_id,
    ExerciseSet.set_order,
)


class ImuSample(Base):
    __tablename__ = "imu_sample"

    imu_sample_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    exercise_set_id: Mapped[int] = mapped_column(
        ForeignKey("exercise_set.exercise_set_id", ondelete="CASCADE"),
        nullable=False,
    )
    timestamp_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    ax: Mapped[float] = mapped_column(Float, nullable=False)
    ay: Mapped[float] = mapped_column(Float, nullable=False)
    az: Mapped[float] = mapped_column(Float, nullable=False)
    gx: Mapped[float] = mapped_column(Float, nullable=False)
    gy: Mapped[float] = mapped_column(Float, nullable=False)
    gz: Mapped[float] = mapped_column(Float, nullable=False)
    has_contact: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )

    exercise_set: Mapped["ExerciseSet"] = relationship(
        back_populates="imu_samples"
    )


Index(
    "idx_imu_sample_set_time",
    ImuSample.exercise_set_id,
    ImuSample.timestamp_utc.asc(),
)


class LlmExplanation(Base):
    __tablename__ = "llm_explanation"
    __table_args__ = (
        CheckConstraint(
            "compared_workout_id IS NULL OR compared_workout_id <> workout_id",
            name="ck_llm_explanation_diff_workouts",
        ),
        CheckConstraint(
            "locale IN ('uk-UA', 'en-US')",
            name="ck_llm_explanation_locale",
        ),
    )

    llm_explanation_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    workout_id: Mapped[int] = mapped_column(
        ForeignKey("workout.workout_id", ondelete="CASCADE"),
        nullable=False,
    )
    compared_workout_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("workout.workout_id", ondelete="SET NULL"),
        nullable=True,
    )
    locale: Mapped[str] = mapped_column(
        String(10), nullable=False, default="uk-UA"
    )
    explanation_text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    workout: Mapped["Workout"] = relationship(
        back_populates="explanations", foreign_keys=[workout_id]
    )
    compared_workout: Mapped[Optional["Workout"]] = relationship(
        foreign_keys=[compared_workout_id]
    )

    