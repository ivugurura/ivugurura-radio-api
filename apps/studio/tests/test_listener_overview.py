"""The live listener count and the country list describe the same listeners."""

import datetime
from types import SimpleNamespace

from django.test import TestCase
from django.utils import timezone

from apps.studio.models import (
    ListenerSession,
    ListenerStatBucket,
    Studio,
    StudioMembership,
)
from apps.studio.tests.test_permissions import make_user
from config.schema import schema

QUERY = '{ listenerOverview(studioId: "zz") { activeNow countries { code count } } }'


class ListenerOverviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.studio = Studio.objects.create(slug='zz', display_name='ZZ')
        cls.user = make_user()
        StudioMembership.objects.create(
            studio=cls.studio, user=cls.user, role=StudioMembership.Role.ANALYST
        )

    def session(self, country, seen_seconds_ago=5, ended=False):
        now = timezone.now()
        session = ListenerSession.objects.create(
            studio=self.studio, country=country, ended_at=now if ended else None
        )
        # last_seen is auto_now, so only an update can backdate it.
        ListenerSession.objects.filter(pk=session.pk).update(
            last_seen=now - datetime.timedelta(seconds=seen_seconds_ago)
        )

    def bucket(self, countries):
        ListenerStatBucket.objects.create(
            studio=self.studio,
            interval='MINUTE',
            bucket_start=timezone.now().replace(second=0, microsecond=0),
            active_peak=sum(countries.values()),
            listener_minutes=0,
            countries_json=countries,
        )

    def overview(self):
        result = schema.execute(QUERY, context_value=SimpleNamespace(user=self.user))
        self.assertIsNone(result.errors)
        data = result.data['listenerOverview']
        return data['activeNow'], {c['code']: c['count'] for c in data['countries']}

    def test_countries_match_the_connected_listeners(self):
        self.bucket({'RW': 40, 'US': 7})  # the last minute's peak
        self.session('RW')
        self.session('RW')
        self.session('KE')
        self.session('')  # country unknown
        self.session('US', ended=True)

        self.assertEqual(self.overview(), (4, {'': 1, 'KE': 1, 'RW': 2}))

    def test_no_countries_once_everyone_left(self):
        self.bucket({'RW': 40})
        self.session('RW', ended=True)

        self.assertEqual(self.overview(), (0, {}))

    def test_late_report_keeps_listeners_but_a_silent_studio_does_not(self):
        self.session('RW', seen_seconds_ago=35)
        self.session('KE', seen_seconds_ago=120)

        self.assertEqual(self.overview(), (1, {'RW': 1}))
