"""The newbie-simple risk block and the breakeven controls in the dashboard.

Static contract tests: the markup carries the new ids, the presets only fill the very
same trade-settings fields the advanced grid shows (so no calculation changes), and
every preset value survives trading.cleaned() untouched (i.e. nothing is silently
clamped or invented).
"""
import json
from pathlib import Path
import re
import unittest

import trading

HERE = Path(__file__).resolve().parent


def presets():
    text = (HERE / 'trade.js').read_text(encoding='utf-8')
    block = re.search(r'const RISK_PRESETS = \{(.*?)\n\};', text, re.S).group(0)
    block = block[len('const RISK_PRESETS = '):].rstrip(';')
    block = re.sub(r'([{,])\s*(\w+)\s*:', r'\1"\2":', block)
    block = block.replace("'", '"')
    return json.loads(block)


class SimpleRiskTests(unittest.TestCase):
    def test_dashboard_has_the_simple_block_the_advanced_toggle_and_the_breakeven_controls(self):
        html = (HERE / 'dashboard.html').read_text(encoding='utf-8')
        for i in ('riskSimple', 'riskPreset', 'riskAdvanced', 'riskSummary'):
            self.assertIn('id="%s"' % i, html)
        for i in ('beMode', 'beRr', 'bePct', 'saveBe', 'beMessage', 'beState', 'beLog'):
            self.assertIn('id="%s"' % i, html)
        # the raw grid still exists (every old id is kept) but starts hidden behind the toggle
        self.assertIn('<div class="trade" id="tradeGrid" hidden></div>', html)
        self.assertIn('id="saveTrade"', html)

    def test_three_presets_fill_only_the_existing_trade_fields_and_are_not_clamped(self):
        table = presets()
        self.assertEqual(sorted(table), ['aggressive', 'balanced', 'cautious'])
        for name, values in table.items():
            self.assertEqual(sorted(values), sorted(trading.TRADE_DEFAULT), name)
            out = trading.cleaned(values)
            for key, value in values.items():
                self.assertEqual(out[key], value, '%s.%s would be clamped' % (name, key))
        # the three choices really are different amounts of risk, low to high
        self.assertLess(table['cautious']['risk_pct'], table['balanced']['risk_pct'])
        self.assertLess(table['balanced']['risk_pct'], table['aggressive']['risk_pct'])

    def test_presets_are_wired_into_the_form(self):
        js = (HERE / 'trade.js').read_text(encoding='utf-8')
        self.assertIn('function tradeSet(v)', js)
        self.assertIn("$('riskPreset').onchange", js)
        self.assertIn("$('riskAdvanced').onchange", js)
        self.assertIn("$('tradeGrid').hidden", js)
        self.assertIn('breakeven_settings', js)
        self.assertIn('function seedBe(be)', js)
        dash = (HERE / 'dashboard.js').read_text(encoding='utf-8')
        self.assertIn('seedBe(s.breakeven', dash)
        panel = (HERE / 'panel.js').read_text(encoding='utf-8')
        self.assertIn('function renderBreakeven(be)', panel)
        self.assertIn('renderBreakeven(s.breakeven', panel)

    def test_summary_is_written_in_plain_words(self):
        js = (HERE / 'trade.js').read_text(encoding='utf-8')
        self.assertIn('function riskSummaryText(v)', js)
        for phrase in ('of your balance on each trade', 'stop loss', 'take profit', 'between trades'):
            self.assertIn(phrase, js)


if __name__ == '__main__':
    unittest.main()
