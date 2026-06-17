from datetime import datetime, timedelta, timezone
import random

from sqlalchemy.orm import Session

from .models import AnalyticsEvent


def seed_events(session: Session) -> None:
    # Nếu đã có dữ liệu thì bỏ qua
    existing = session.query(AnalyticsEvent).count()

    if existing > 0:
        print(f"Database already contains {existing} events")
        return

    event_types = [
        "vision.analysis.completed",
        "person.detected",
        "door.opened",
        "door.closed",
        "access.granted",
        "access.denied",
        "sensor.triggered",
        "camera.motion.detected",
    ]

    source_services = [
        "ai-service",
        "iot-service",
        "access-service",
        "camera-service",
    ]

    now = datetime.now(timezone.utc)

    fake_events = []

    for i in range(500):
        event = AnalyticsEvent(
            event_id=f"EVT-{i+1:05d}",
            event_type=random.choice(event_types),
            source_service=random.choice(source_services),
            occurred_at=now - timedelta(
                days=random.randint(0, 30),
                hours=random.randint(0, 23),
                minutes=random.randint(0, 59),
            ),
            payload={
                "demo": True,
                "confidence": random.randint(70, 100),
                "device_id": f"DEVICE-{random.randint(1,20)}",
            },
        )

        fake_events.append(event)

    session.add_all(fake_events)
    session.commit()

    print(f"Seeded {len(fake_events)} analytics events")