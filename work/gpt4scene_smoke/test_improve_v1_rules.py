import unittest
from improve_v1_rules import classify,postprocess
class Rules(unittest.TestCase):
    def test_clear_color_questions(self):
        for q in ['What color is the chair?',"What's the color of the couch?",'What is the colour of the floor?','Which color are the cabinets?','What are the colors of the curtains?',"What’s the color of the wall?"]:
            with self.subTest(q=q):self.assertEqual(classify(q),'颜色')
    def test_location_heads(self):
        for q in ['Where is the chair?','What is the location of the chair?','Which direction is the door?','What side of the room is the bed on?','In which room is the sink?','On what part of the kitchen is the TV located?']:
            with self.subTest(q=q):self.assertEqual(classify(q),'位置')
    def test_object_and_attribute_questions_stay_other(self):
        for q in ['What is on the wall?','What object is next to the sink?','What is the red object called?','Which chair is blue?','What material is the counter?','What is located beside the door?']:
            with self.subTest(q=q):self.assertEqual(classify(q),'其他what/which')
        self.assertEqual(classify('How many chairs are there?'),'计数')
        self.assertEqual(classify('Is the door open?'),'其他问句')
    def test_cleanup_keeps_content_and_count(self):
        self.assertEqual(postprocess('brown <OBJ007> (Frame 21)','颜色'),'brown')
        self.assertEqual(postprocess('object ID 12, beside the bed','位置'),'beside the bed')
        self.assertEqual(postprocess('3','计数'),'3')
        self.assertEqual(postprocess('3','其他what/which'),'')
        self.assertEqual(postprocess('two','计数'),'two')
        self.assertEqual(postprocess('room 3','位置'),'room 3')
if __name__=='__main__':unittest.main()
