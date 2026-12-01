import json
from sqlalchemy import select
from .models import SalonSettings, Service, Therapist, WorkSchedule, Zone

# Anatomical left/right always refer to the person, not to the viewer.
ZONE_DATA = [
    ('head', 'Głowa', 10), ('neck', 'Kark i szyja', 10),
    ('left_shoulder', 'Lewy bark', 10), ('right_shoulder', 'Prawy bark', 10),
    ('chest', 'Klatka piersiowa', 15), ('abdomen', 'Brzuch', 15),
    ('upper_back', 'Górna część pleców', 20), ('lower_back', 'Dolna część pleców', 10),
    ('left_upper_arm', 'Lewe ramię', 10), ('right_upper_arm', 'Prawe ramię', 10),
    ('left_forearm', 'Lewe przedramię', 10), ('right_forearm', 'Prawe przedramię', 10),
    ('left_hand', 'Lewa dłoń', 5), ('right_hand', 'Prawa dłoń', 5),
    ('left_armpit', 'Lewa okolica pod pachą', 5), ('right_armpit', 'Prawa okolica pod pachą', 5),
    ('left_hip', 'Lewe biodro', 10), ('right_hip', 'Prawe biodro', 10),
    ('left_thigh', 'Lewe udo', 20), ('right_thigh', 'Prawe udo', 20),
    ('left_calf', 'Lewa łydka', 5), ('right_calf', 'Prawa łydka', 5),
    ('left_foot', 'Lewa stopa', 10), ('right_foot', 'Prawa stopa', 10),
]
ZONES = [(key, name) for key, name, _ in ZONE_DATA]
SERVICES = [
    (1, 'Masaż relaksacyjny', 'Spokojny rytm, ciepły olejek i chwila tylko dla Ciebie.', 60, 180, 'Relaks', 'lotus', ['neck', 'upper_back', 'lower_back', 'left_foot', 'right_foot']),
    (2, 'Masaż klasyczny', 'Uważna praca z mięśniami. Wróć do codziennej lekkości.', 60, 200, 'Regeneracja', 'hands', ['neck', 'left_shoulder', 'right_shoulder', 'upper_back', 'lower_back']),
    (3, 'Masaż sportowy', 'Skupiona regeneracja barków, pleców i ud po treningu.', 90, 260, 'Aktywność', 'spark', ['left_shoulder', 'right_shoulder', 'upper_back', 'lower_back', 'left_thigh', 'right_thigh']),
    (4, 'Masaż gorącymi kamieniami', 'Otulające ciepło i spokojny rytm dla całego ciała.', 90, 280, 'Rytuał', 'stones', ['neck', 'upper_back', 'lower_back', 'left_thigh', 'right_thigh', 'left_calf', 'right_calf']),
    (5, 'Kark i barki', 'Przerwa od ekranu. Uwolnij napięcie szyi i barków.', 30, 120, 'Relaks', 'leaf', ['neck', 'left_shoulder', 'right_shoulder']),
    (6, 'Stopy i łydki', 'Mały rytuał dla zmęczonych nóg. Poczuj lekkość.', 30, 100, 'Regeneracja', 'wave', ['left_foot', 'right_foot', 'left_calf', 'right_calf']),
]
DEFAULT_POLICY = {'price_per_minute': 3, 'slot_step': 15, 'lead_minutes': 30, 'horizon_days': 60, 'hold_minutes': 5}


def seed(Session):
    with Session.begin() as db:
        first = db.get(SalonSettings, 'catalog_version') is None
        for order, (key, name, minutes) in enumerate(ZONE_DATA):
            if not db.get(Zone, key):
                db.add(Zone(id=key, name=name, duration_minutes=minutes, active=True, sort_order=order))
        db.flush()
        if first:
            for z in db.scalars(select(Zone).where(Zone.id.in_(['shoulders', 'back', 'arms', 'legs', 'feet']))):
                z.active = False
            for sid, name, desc, duration, price, category, icon, zones in SERVICES:
                s = db.get(Service, sid)
                if not s:
                    s = Service(id=sid, name=name, description=desc, price=price, category=category, icon=icon)
                    db.add(s)
                s.duration = duration
                s.zones = [db.get(Zone, key) for key in zones]
            if not db.scalar(select(Service).where(Service.is_custom.is_(True))):
                db.add(Service(name='Twój masaż', description='Sesja ułożona z wybranych stref.', duration=0, price=0, category='Indywidualny', icon='body', is_custom=True))
            db.add(SalonSettings(key='catalog_version', value='2'))
        if not db.get(SalonSettings, 'policy'):
            db.add(SalonSettings(key='policy', value=json.dumps(DEFAULT_POLICY)))
        for tid, name, specialty, initials in [(1, 'Anna Kowalska', 'Relaks i masaż klasyczny', 'AK'), (2, 'Michał Nowak', 'Masaż sportowy i regeneracja', 'MN'), (3, 'Julia Wiśniewska', 'Rytuały i gorące kamienie', 'JW')]:
            if not db.get(Therapist, tid):
                db.add(Therapist(id=tid, name=name, specialty=specialty, initials=initials))
                db.flush()
            for weekday in range(6):
                if not db.scalar(select(WorkSchedule).where(WorkSchedule.therapist_id == tid, WorkSchedule.weekday == weekday)):
                    db.add(WorkSchedule(therapist_id=tid, weekday=weekday, start_minute=600, end_minute=1080 if weekday < 5 else 960))
