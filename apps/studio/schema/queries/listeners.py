import datetime

import graphene
from django.db.models import Count
from django.utils import timezone
from graphene import Argument

from apps.studio.models.analytics import ListenerSession, ListenerStatBucket
from apps.studio.models.base import Studio
from apps.studio.schema.types import CountryCount, ListenerOverview, TimeRange
from apps.studio.services.permissions import Perm, require_perm

# How long an open session counts as connected after the studio last named it.
# The studio reports every EVENT_FLUSH_INTERVAL (15 s), so this tolerates two
# late or failed reports before the live count drops to zero.
ACTIVE_GRACE_PERIOD = datetime.timedelta(seconds=45)


class ListenerQuery(graphene.ObjectType):
    listener_overview = graphene.Field(
        ListenerOverview,
        studio_id=Argument(graphene.String, required=True),
        range=Argument(
            TimeRange, required=False, default_value=TimeRange.LAST_24_HOURS
        ),
    )

    @require_perm(Perm.VIEW_ANALYTICS)
    def resolve_listener_overview(
        self, info, studio: Studio, range: str = "LAST_24_HOURS"
    ):
        now = timezone.now()
        if range == TimeRange.LAST_7_DAYS.value:
            since = now - datetime.timedelta(days=7)
        else:
            since = now - datetime.timedelta(days=1)

        # Open sessions the studio reported recently. radio-studio already merges
        # a listener's reconnects and parallel tabs into one session, so this
        # counts listeners. ended_at drops a closed session at once; last_seen
        # covers the studio going away without reporting ends.
        open_sessions = ListenerSession.objects.filter(
            studio=studio,
            ended_at__isnull=True,
            last_seen__gte=now - ACTIVE_GRACE_PERIOD,
        )
        # Both live figures come from this one query, so the countries always add
        # up to active_now. An empty code is a listener whose country is unknown.
        countries = [
            CountryCount(code=row["country"], count=row["count"])
            for row in open_sessions.values("country")
            .annotate(count=Count("id"))
            .order_by("country")
        ]
        active_now = sum(c.count for c in countries)

        minute_buckets = ListenerStatBucket.objects.filter(
            studio=studio, interval="MINUTE", bucket_start__gte=since
        )
        peak_last_24h = 0
        peak_last_hour = 0
        listener_minutes_last_24h = 0

        one_hour_ago = now - datetime.timedelta(hours=1)
        for b in minute_buckets:
            listener_minutes_last_24h += b.listener_minutes or 0
            if b.active_peak and b.active_peak > peak_last_24h:
                peak_last_24h = b.active_peak
            if (
                b.bucket_start >= one_hour_ago
                and b.active_peak
                and b.active_peak > peak_last_hour
            ):
                peak_last_hour = b.active_peak

        return ListenerOverview(
            studio_id=str(studio.slug),
            active_now=active_now,
            peak_last_hour=peak_last_hour,
            peak_last_24h=peak_last_24h,
            listener_minutes_last_24h=listener_minutes_last_24h,
            countries=countries,
        )
