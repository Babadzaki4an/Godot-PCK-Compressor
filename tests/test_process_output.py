import unittest

from app.utils.process_output import decode_process_output


class ProcessOutputDecodingTests(unittest.TestCase):
    def test_utf8_russian(self):
        self.assertEqual(decode_process_output("Ошибка обновления".encode("utf-8")), "Ошибка обновления")

    def test_utf16_with_bom(self):
        value = "Ошибка обновления"
        self.assertEqual(decode_process_output(value.encode("utf-16")), value)

    def test_cp1251_russian(self):
        value = "Ошибка обновления"
        self.assertEqual(decode_process_output(value.encode("cp1251")), value)

    def test_cp866_russian(self):
        value = "Ошибка обновления"
        self.assertEqual(decode_process_output(value.encode("cp866")), value)

    def test_none_and_text(self):
        self.assertEqual(decode_process_output(None), "")
        self.assertEqual(decode_process_output("already decoded"), "already decoded")


if __name__ == "__main__":
    unittest.main()
