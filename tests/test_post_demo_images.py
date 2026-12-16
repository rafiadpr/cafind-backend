import unittest
from app.schemas.normalizers import clean_optional_image

class ImageTests(unittest.TestCase):
    def test_missing_and_blank_image(self):
        for value in [None, '', '  ', 'null', ' NULL ']:
            self.assertIsNone(clean_optional_image(value))

    def test_existing_image_is_kept(self):
        self.assertEqual(clean_optional_image(' https://example.com/cafe.jpg '),
                         'https://example.com/cafe.jpg')
