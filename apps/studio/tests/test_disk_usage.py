import tempfile
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings

from apps.studio.models import Studio
from apps.studio.schema.queries.dashboard import _compute_capacity
from apps.studio.services.disk_usage import studio_disk_usage

GIB = 1024**3


class StudioDiskUsageTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        override = override_settings(RADIO_STUDIOS_ROOT=self.root)
        override.enable()
        self.addCleanup(override.disable)

        patcher = mock.patch('apps.studio.services.disk_usage.shutil.disk_usage')
        self.disk_usage = patcher.start()
        self.disk_usage.return_value = mock.Mock(free=1000)
        self.addCleanup(patcher.stop)

        self.rw = Studio.objects.create(slug='rw', display_name='RW')
        self.en = Studio.objects.create(slug='en', display_name='EN')

    def write(self, rel, size):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'x' * size)

    def test_total_is_free_space_plus_own_usage(self):
        self.write('rw/library/mp3/128/a.mp3', 200)
        self.write('rw/artwork/a.jpg', 50)
        self.write('en/library/mp3/128/b.mp3', 30)

        self.assertEqual(studio_disk_usage(self.rw), (250, 1250))
        self.assertEqual(studio_disk_usage(self.en), (30, 1030))

    def test_missing_folders_count_as_empty(self):
        with override_settings(RADIO_STUDIOS_ROOT=self.root / 'not' / 'there'):
            self.assertEqual(studio_disk_usage(self.rw), (0, 1000))
        self.disk_usage.assert_called_with(self.root)

    def test_capacity_reports_gib(self):
        with mock.patch(
            'apps.studio.schema.queries.dashboard.studio_disk_usage',
            return_value=(20 * GIB, 170 * GIB),
        ):
            capacity = _compute_capacity(self.rw)
        self.assertEqual(capacity['diskUsedGb'], 20)
        self.assertEqual(capacity['diskQuotaGb'], 170)
