"""service/convert.py: Apple Lossless becomes FLAC with the same samples; other files are left alone. Needs ffmpeg."""
import os, shutil, subprocess, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'service'))
import convert


def ffmpeg(*args): return subprocess.run(['ffmpeg', '-v', 'error', '-y', *args], capture_output=True, check=True).stdout
def samples(path): return ffmpeg('-i', path, '-f', 's16le', '-')


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'ffmpeg is not installed')
class Convert(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(); self.cache = os.path.join(self.dir, 'cache')
        self.addCleanup(shutil.rmtree, self.dir)

    def song(self, name, codec):
        path = os.path.join(self.dir, name)
        ffmpeg('-f', 'lavfi', '-i', 'sine=frequency=440:duration=1', '-c:a', codec, path)
        return path

    def test_alac_becomes_flac_with_the_same_samples(self):
        src = self.song('a.m4a', 'alac'); out = convert.flac(src, self.cache)
        self.assertTrue(out.endswith('.flac'))
        self.assertEqual(samples(out), samples(src))
        self.assertEqual(convert.flac(src, self.cache), out)

    def test_other_files_are_left_alone(self):
        self.assertIsNone(convert.flac(self.song('b.m4a', 'aac'), self.cache))
        self.assertIsNone(convert.flac(self.song('c.wav', 'pcm_s16le'), self.cache))
        self.assertIsNone(convert.flac(os.path.join(self.dir, 'gone.m4a'), self.cache))

    def test_only_the_last_few_are_kept(self):
        for i in range(convert.KEEP + 3): convert.flac(self.song(f'{i}.m4a', 'alac'), self.cache)
        self.assertEqual(len(os.listdir(self.cache)), convert.KEEP)


if __name__ == '__main__':
    unittest.main()
