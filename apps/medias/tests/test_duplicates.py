import tempfile
from decimal import Decimal
from pathlib import Path

from django.test import TestCase, override_settings

from apps.medias.models import Track
from apps.medias.services.duplicates import audio_bytes, find_similar_duplicate
from apps.studio.models import Studio

AUDIO = 16000 * 240  # about 4 minutes at 128 kbps


def id3_header(tag_size: int) -> bytes:
    syncsafe = bytes((tag_size >> s) & 0x7F for s in (21, 14, 7, 0))
    return b'ID3\x03\x00\x00' + syncsafe


class AudioBytesTests(TestCase):
    def test_strips_id3v2_tag(self):
        with tempfile.NamedTemporaryFile(suffix='.mp3') as f:
            f.write(id3_header(5000) + b'\0' * 5000 + b'\xff' * 1234)
            f.flush()
            self.assertEqual(audio_bytes(Path(f.name)), 1234)

    def test_file_without_tag_and_missing_file(self):
        with tempfile.NamedTemporaryFile(suffix='.mp3') as f:
            f.write(b'\xff' * 999)
            f.flush()
            self.assertEqual(audio_bytes(Path(f.name)), 999)
        self.assertIsNone(audio_bytes(Path('/nonexistent/x.mp3')))


class FindSimilarDuplicateTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        override = override_settings(RADIO_STUDIOS_ROOT=self.root)
        override.enable()
        self.addCleanup(override.disable)
        self.studio = Studio.objects.create(slug='rw', display_name='RW')
        self.n = 0

    def make_track(self, duration, audio_size=AUDIO, tag_size=0, **fields):
        self.n += 1
        rel = f'library/mp3/128/{self.n}.mp3'
        path = self.root / 'rw' / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        head = id3_header(tag_size) + b'\0' * tag_size if tag_size else b''
        path.write_bytes(head + b'\xff' * audio_size)
        return Track.objects.create(
            studio=self.studio,
            content_hash=f'{self.n:064d}',
            state=Track.State.READY,
            duration_seconds=Decimal(str(duration)),
            processed_rel_path=rel,
            **fields,
        )

    def new_track(self, **fields):
        return Track.objects.create(
            studio=self.studio,
            content_hash='f' * 64,
            state=Track.State.PROCESSING,
            **fields,
        )

    def test_same_length_and_size_with_different_tags_is_flagged(self):
        original = self.make_track(240.0, tag_size=80000, title='a.mp3')
        track = self.new_track(title='renamed.mp3')
        self.assertEqual(find_similar_duplicate(track, 240.05, AUDIO + 100), original)

    def test_different_size_is_not_flagged(self):
        self.make_track(240.0)
        track = self.new_track(title='x.mp3')
        self.assertIsNone(find_similar_duplicate(track, 240.05, AUDIO + 50000))

    def test_length_outside_tight_window_is_not_flagged(self):
        self.make_track(240.0)
        track = self.new_track(title='x.mp3')
        self.assertIsNone(find_similar_duplicate(track, 241.0, AUDIO))

    def test_same_title_and_artist_within_two_seconds_is_flagged(self):
        original = self.make_track(240.0, title='Ndi Umukristo', artist='Choir')
        track = self.new_track(title='ndi umukristo', artist='CHOIR')
        self.assertEqual(find_similar_duplicate(track, 241.5, AUDIO * 2), original)

    def test_failed_tracks_and_unknown_duration_are_ignored(self):
        failed = self.make_track(240.0)
        failed.state = Track.State.FAILED
        failed.save(update_fields=['state'])
        track = self.new_track(title='x.mp3')
        self.assertIsNone(find_similar_duplicate(track, 240.0, AUDIO))
        self.assertIsNone(find_similar_duplicate(track, 0, AUDIO))
