"""Breakeven rule tests: the trigger maths, the stop move, and the safety rails.

Everything here is offline: the MT5 link is a small stand-in that answers like the local
bindings and like the MCP lookalike (positions_get / symbol_info_tick / symbol_info /
order_send with TRADE_ACTION_SLTP).  No order leaves the machine.
"""
from pathlib import Path
import tempfile
import types
import unittest

import app
import breakeven


class FakeLink:
    """Answers like MetaTrader5 (local) and like mcp_mt5: same attributes, same request."""
    TRADE_ACTION_SLTP = 6
    TRADE_RETCODE_DONE = 10009

    def __init__(self, positions, bid=100.0, ask=100.0, stops_level=0.0, point=0.01,
                 retcode=10009, comment='done', change_sl=True):
        self.positions = positions
        self.bid, self.ask = bid, ask
        self.stops_level, self.point = stops_level, point
        self.retcode, self.comment, self.change_sl = retcode, comment, change_sl
        self.sent = []

    def positions_get(self, symbol=None):
        return tuple(self.positions)

    def symbol_info_tick(self, symbol):
        return types.SimpleNamespace(bid=self.bid, ask=self.ask)

    def symbol_info(self, symbol):
        return types.SimpleNamespace(trade_stops_level=self.stops_level, point=self.point)

    def order_send(self, request):
        self.sent.append(request)
        if self.retcode == self.TRADE_RETCODE_DONE and self.change_sl:
            for pos in self.positions:
                if pos.ticket == request['position']:
                    pos.sl = request['sl']
        return types.SimpleNamespace(retcode=self.retcode, comment=self.comment, order=request['position'])


def position(ticket=101, symbol='Volatility 75 Index', type=0, price_open=100.0, sl=99.0, tp=103.0):
    return types.SimpleNamespace(ticket=ticket, symbol=symbol, type=type, volume=0.01,
                                 price_open=price_open, sl=sl, tp=tp, profit=0.0)


class TriggerTests(unittest.TestCase):
    def test_defaults_are_off_and_cleaned_clamps_like_the_trade_settings(self):
        self.assertEqual(breakeven.cleaned(None), {'mode': 'off', 'rr': 1.0, 'pct': 1.0})
        out = breakeven.cleaned({'mode': 'rr', 'rr': 99, 'pct': -4, 'junk': 1})
        self.assertEqual(out, {'mode': 'rr', 'rr': 50.0, 'pct': 0.01})
        self.assertEqual(breakeven.cleaned({'mode': 'nope'})['mode'], 'off')

    def test_trigger_is_r_multiple_or_percent_of_price(self):
        rr = breakeven.cleaned({'mode': 'rr', 'rr': 1.5})
        self.assertAlmostEqual(breakeven.trigger(rr, 100.0, 2.0), 3.0)      # 1.5 x the 2.0 risk
        pct = breakeven.cleaned({'mode': 'percent', 'pct': 2.0})
        self.assertAlmostEqual(breakeven.trigger(pct, 100.0, 2.0), 2.0)     # 2% of 100

    def test_off_never_moves(self):
        out = breakeven.decide('BUY', 100.0, 1.0, 99.0, 500.0, 500.0, breakeven.cleaned(None))
        self.assertFalse(out['move'])
        self.assertEqual(out['reason'], 'breakeven is off')

    def test_buy_moves_to_entry_once_price_has_travelled_the_trigger(self):
        rule = breakeven.cleaned({'mode': 'rr', 'rr': 1.0})
        early = breakeven.decide('BUY', 100.0, 1.0, 99.0, 100.5, 100.6, rule)
        self.assertFalse(early['move'])
        self.assertIn('not yet', early['reason'])
        hit = breakeven.decide('BUY', 100.0, 1.0, 99.0, 101.0, 101.1, rule)
        self.assertTrue(hit['move'])
        self.assertEqual(hit['sl'], 100.0)

    def test_sell_measures_the_ask_and_moves_the_stop_down_to_entry(self):
        rule = breakeven.cleaned({'mode': 'rr', 'rr': 1.0})
        early = breakeven.decide('SELL', 100.0, 1.0, 101.0, 99.5, 99.6, rule)
        self.assertFalse(early['move'])                                      # ask only 0.4 below
        hit = breakeven.decide('SELL', 100.0, 1.0, 101.0, 98.7, 99.0, rule)
        self.assertTrue(hit['move'])
        self.assertEqual(hit['sl'], 100.0)

    def test_percent_trigger(self):
        rule = breakeven.cleaned({'mode': 'percent', 'pct': 0.5})
        self.assertFalse(breakeven.decide('BUY', 200.0, 5.0, 195.0, 200.9, 201.0, rule)['move'])
        out = breakeven.decide('BUY', 200.0, 5.0, 195.0, 201.0, 201.1, rule)
        self.assertTrue(out['move'])
        self.assertEqual(out['sl'], 200.0)

    def test_a_stop_already_at_breakeven_is_left_alone(self):
        rule = breakeven.cleaned({'mode': 'rr', 'rr': 1.0})
        out = breakeven.decide('BUY', 100.0, 1.0, 100.0, 105.0, 105.1, rule)
        self.assertFalse(out['move'])
        self.assertIn('already at breakeven', out['reason'])

    def test_broker_minimum_stop_distance_is_respected(self):
        # 720 points x 0.001 = 0.720: entry 0.5 from the price would be refused (10016)
        rule = breakeven.cleaned({'mode': 'rr', 'rr': 0.4})
        out = breakeven.decide('BUY', 100.0, 1.0, 99.0, 100.5, 100.6, rule, stops_level=720, point=0.001)
        self.assertFalse(out['move'])
        self.assertIn('Invalid stops', out['reason'])
        far = breakeven.decide('BUY', 100.0, 1.0, 99.0, 101.0, 101.1, rule, stops_level=720, point=0.001)
        self.assertTrue(far['move'])


class CycleTests(unittest.TestCase):
    def desk(self, tmp, trades, rule):
        d = app.Desk(Path(tmp) / 'state.json')
        d.settings['breakeven'] = breakeven.cleaned(rule)
        d.trades = trades
        return d

    def trade(self, **kw):
        row = dict(time=1, ticket=101, symbol='Volatility 75 Index', side='BUY', lots=0.01,
                   entry=100.0, sl=99.0, tp=103.0, frame='M1', pattern='p', risk=1.0, rr=3.0,
                   verified=True)
        row.update(kw)
        return row

    def test_stop_moves_to_entry_tp_untouched_and_only_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            desk = self.desk(tmp, [self.trade()], {'mode': 'rr', 'rr': 1.0})
            link = FakeLink([position()], bid=101.0, ask=101.1)
            first = breakeven.cycle(desk, link)
            self.assertEqual(len(first), 1)
            self.assertTrue(first[0]['ok'])
            self.assertEqual(len(link.sent), 1)
            self.assertEqual(link.sent[0]['action'], FakeLink.TRADE_ACTION_SLTP)
            self.assertEqual((link.sent[0]['sl'], link.sent[0]['tp']), (100.0, 103.0))
            self.assertTrue(desk.trades[0]['be_done'])
            self.assertEqual(desk.trades[0]['be_sl'], 100.0)
            self.assertTrue(desk.be_log and desk.be_log[0]['ticket'] == 101)
            # second pass: the trade is done - no second request
            again = breakeven.cycle(desk, link)
            self.assertEqual(again, [])
            self.assertEqual(len(link.sent), 1)
            # and the rule and the log survive a save/load
            back = app.Desk(Path(tmp) / 'state.json')
            self.assertEqual(back.settings['breakeven'], {'mode': 'rr', 'rr': 1.0, 'pct': 1.0})
            self.assertTrue(back.trades[0]['be_done'])
            self.assertEqual(back.be_log[0]['ticket'], 101)

    def test_rule_off_does_nothing_at_all(self):
        with tempfile.TemporaryDirectory() as tmp:
            desk = self.desk(tmp, [self.trade()], {'mode': 'off'})
            link = FakeLink([position()], bid=500.0, ask=500.1)
            self.assertEqual(breakeven.cycle(desk, link), [])
            self.assertEqual(link.sent, [])

    def test_only_trades_this_app_recorded_are_touched(self):
        with tempfile.TemporaryDirectory() as tmp:
            desk = self.desk(tmp, [], {'mode': 'rr', 'rr': 1.0})
            link = FakeLink([position(ticket=999)], bid=500.0, ask=500.1)
            self.assertEqual(breakeven.cycle(desk, link), [])
            self.assertEqual(link.sent, [])

    def test_broker_refusal_is_logged_and_retried_next_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            desk = self.desk(tmp, [self.trade()], {'mode': 'rr', 'rr': 1.0})
            link = FakeLink([position()], bid=101.0, ask=101.1, retcode=10016, comment='Invalid stops')
            first = breakeven.cycle(desk, link)
            self.assertFalse(first[0]['ok'])
            self.assertEqual(first[0]['retcode'], 10016)
            self.assertIn('Invalid stops', first[0]['why'])
            self.assertFalse(desk.trades[0].get('be_done'))
            link.retcode, link.comment = 10009, 'done'
            second = breakeven.cycle(desk, link)
            self.assertTrue(second[0]['ok'])
            self.assertTrue(desk.trades[0]['be_done'])

    def test_a_filled_answer_that_did_not_move_the_stop_is_not_marked_done(self):
        with tempfile.TemporaryDirectory() as tmp:
            desk = self.desk(tmp, [self.trade()], {'mode': 'rr', 'rr': 1.0})
            link = FakeLink([position()], bid=101.0, ask=101.1, change_sl=False)
            out = breakeven.cycle(desk, link)
            self.assertFalse(out[0]['ok'])
            self.assertFalse(desk.trades[0].get('be_done'))

    def test_a_closed_position_is_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            desk = self.desk(tmp, [self.trade()], {'mode': 'rr', 'rr': 1.0})
            link = FakeLink([], bid=101.0, ask=101.1)
            self.assertEqual(breakeven.cycle(desk, link), [])
            self.assertTrue(desk.trades[0].get('be_closed'))
            self.assertEqual(link.sent, [])

    def test_a_transport_error_is_logged_not_raised(self):
        with tempfile.TemporaryDirectory() as tmp:
            desk = self.desk(tmp, [self.trade()], {'mode': 'rr', 'rr': 1.0})

            class Broken(FakeLink):
                def positions_get(self, symbol=None):
                    raise RuntimeError('MCP session not attached')

            self.assertEqual(breakeven.cycle(desk, Broken([])), [])
            self.assertIn('MCP session not attached', desk.be_log[0]['reasons'][0])

    def test_sell_side_moves_the_stop_to_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            desk = self.desk(tmp, [self.trade(side='SELL', sl=101.0, tp=97.0, entry=100.0)],
                             {'mode': 'rr', 'rr': 1.0})
            pos = position(type=1, sl=101.0, tp=97.0)
            link = FakeLink([pos], bid=98.0, ask=98.5)
            out = breakeven.cycle(desk, link)
            self.assertTrue(out[0]['ok'])
            self.assertEqual(link.sent[0]['sl'], 100.0)
            self.assertEqual(link.sent[0]['tp'], 97.0)


class SettingsSurfaceTests(unittest.TestCase):
    def test_set_breakeven_round_trip_snapshot_and_bridge(self):
        with tempfile.TemporaryDirectory() as tmp:
            desk = app.Desk(Path(tmp) / 'state.json')
            self.assertEqual(desk.snapshot()['breakeven']['mode'], 'off')
            bridge = app.Bridge(desk)
            out = bridge.breakeven_settings({'mode': 'percent', 'pct': 0.75})
            self.assertTrue(out['ok'])
            self.assertEqual(out['breakeven'], {'mode': 'percent', 'rr': 1.0, 'pct': 0.75})
            view = desk.snapshot()['breakeven']
            self.assertEqual(view['mode'], 'percent')
            self.assertIn('percent', view['modes'])
            self.assertEqual(view['pending'], 0)
            self.assertEqual(app.Desk(Path(tmp) / 'state.json').settings['breakeven']['pct'], 0.75)

    def test_pending_counts_open_trades_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            desk = app.Desk(Path(tmp) / 'state.json')
            desk.trades = [dict(ticket=1), dict(ticket=2, be_done=True), dict(ticket=3, be_closed=True)]
            self.assertEqual(desk.breakeven_view()['pending'], 1)


if __name__ == '__main__':
    unittest.main()
