"""Windows OCR routing with mocked binaries and no external processes."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import windows_ocr, sources


class WindowsOcrTests(unittest.TestCase):
    exe=r"C:\Program Files\Tesseract-OCR\tesseract.exe"

    def setUp(self):
        for name,attr,kw in [(sys,"platform",{"new":"win32"}),
                             (windows_ocr,"_executable",{"return_value":self.exe}),
                             (subprocess,"run",{})]:
            obj=patch.object(name,attr,**kw)
            self.run=obj.start()
            self.addCleanup(obj.stop)
        self.im=Image.new("RGB",(60,50),"white")

    @staticmethod
    def reply(data):
        return subprocess.CompletedProcess([],0,data)

    def test_probes_before_passing_pixels_to_stdin(self):
        self.run.side_effect=[self.reply(b"eng\r\nchi_sim\r\n"),self.reply("虚构文字".encode())]
        self.assertEqual(sources._ocr(self.im),"虚构文字")
        one,two=self.run.call_args_list
        self.assertEqual(one.args[0],[self.exe,"--list-langs"])
        self.assertEqual(one.kwargs["input"],b"")
        self.assertEqual(two.args[0],[self.exe,"stdin","stdout","-l","chi_sim+eng"])
        self.assertTrue(two.kwargs["input"].startswith(b"\x89PNG"))
        self.assertFalse(two.kwargs.get("shell"))
        self.assertEqual(two.kwargs["stderr"],subprocess.DEVNULL)

    def test_missing_languages_no_image_sent(self):
        self.run.return_value=self.reply(b"eng\n")
        with self.assertRaisesRegex(ValueError,"chi_sim"):
            sources._ocr(self.im)
        self.assertEqual(self.run.call_count,1)
        self.assertEqual(self.run.call_args.kwargs["input"],b"")

    def test_failures_and_no_data_disclosure(self):
        for e in (OSError("secret"),subprocess.TimeoutExpired("secret",5),
                  self.reply(b" "),self.reply(b"\x00"),self.reply(b"\xff")):
            self.run.side_effect=[self.reply(b"eng\nchi_sim\n"),e]
            with self.assertRaises(ValueError) as caught:
                sources._ocr(self.im)
            self.assertNotIn("secret",str(caught.exception))

    def test_no_executable_no_process(self):
        with patch.object(windows_ocr,"_executable",side_effect=ValueError("OCR 组件")):
            with self.assertRaisesRegex(ValueError,"OCR 组件"):
                sources._ocr(self.im)
            self.run.assert_not_called()
