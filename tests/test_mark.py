"""Small state/dispatch tests. No process or network access."""
import runpy
import unittest
from pathlib import Path
from unittest.mock import Mock

hook = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'plugins/complete-mark/hooks/mark.py'))


class MarkTests(unittest.TestCase):
    def test_transitions_and_idempotence(self):
        body = '标题 · ✅ 保留 🚫'
        for previous in ['', '✅ ', '🚫 ', '✅🚫 ✅  ', '🚫\ufe0f ']:
            for command, prefix in [('done', '✅ '), ('drop', '🚫 '), ('undone', '')]:
                self.assertEqual(hook['new_title'](previous + body, command), prefix + body)

    def test_dispatch(self):
        for command in ['done', 'drop', 'undone']:
            for prefix in ['$', '$complete-mark:']:
                self.assertEqual(hook['action_for'](prefix + command + ' '), command)
        for prompt in ['', '废弃这个代码方案', '这个功能完成了', '不要标记为完成',
                       '$done\n继续', '$drop!', '请解释 $done', '[$complete-mark:done](other)',
                       '$another:done', '把对话标记为完成并归档']:
            self.assertIsNone(hook['action_for'](prompt))

    def test_unchanged_title_does_not_write(self):
        call = Mock(return_value={'thread': {'id': 'current', 'name': '✅ 原标题'}})
        hook['rename'](call, 'current', 'done')
        call.assert_called_once_with('thread/read', threadId='current', includeTurns=False)

    def test_safe_stop(self):
        for reads in [[('wrong', '标题')], [('current', None)], [('current', '🚫 ✅ ')],
                      [('current', '标题'), ('current', '已变化')]]:
            call = Mock(side_effect=[{'thread': {'id': tid, 'name': name}} for tid, name in reads])
            with self.assertRaises(hook['Stop']):
                hook['rename'](call, 'current', 'done')
            self.assertTrue(all(c.args[0] == 'thread/read' for c in call.call_args_list))


if __name__ == '__main__':
    unittest.main()
