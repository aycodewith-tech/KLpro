"""Breakeven rule for KeyLevels Pro: move a trade's stop loss to its entry price.

Two ways to say when:

    mode = 'rr'       the trade has travelled `rr` times its own risk (entry - stop)
    mode = 'percent'  price has moved `pct` percent in the trade's favour

Nothing else in the app changes: the ticket maths (trading.build), the account gate
(execution.gate) and the order sender (execution.send) are untouched.  This module only
*reads* the trades the dashboard recorded (desk.trades, so only positions this app
opened are ever touched) and sends a plain TRADE_ACTION_SLTP request that moves the stop
to the entry price and leaves the take profit exactly where it was.

The stop is only ever moved *to* breakeven, never past it and never further away, and a
trade is moved once: when the broker confirms the new stop the trade is marked be_done.
"""
import time

from trading import number

MODES = ('off', 'rr', 'percent')
MODE_LABELS = {'off': 'Off', 'rr': 'When profit reaches an R multiple',
               'percent': 'When price moves a % in my favour'}

DEFAULTS = {'mode': 'off', 'rr': 1.0, 'pct': 1.0}
BOUNDS = {'rr': (0.1, 50.0), 'pct': (0.01, 50.0)}


def cleaned(raw, base=None):
    """Same shape/clamp contract as trading.cleaned - unknown keys are ignored."""
    out = dict(DEFAULTS if base is None else base)
    raw = raw if isinstance(raw, dict) else {}
    for key, (low, high) in BOUNDS.items():
        if key in raw:
            out[key] = min(max(number(raw[key], out[key]), low), high)
    if raw.get('mode') in MODES:
        out['mode'] = raw['mode']
    return out


def trigger(settings, entry, risk):
    """How far price must move in the trade's favour before the stop goes to breakeven."""
    if settings.get('mode') == 'percent':
        return number(entry) * number(settings.get('pct'), 1.0) / 100.0
    return number(settings.get('rr'), 1.0) * number(risk)


def decide(side, entry, risk, current_sl, bid, ask, settings, stops_level=0.0, point=0.0):
    """Should this position's stop move to breakeven right now?

    side        'BUY' / 'SELL'
    entry       the position's open price
    risk        |entry - the stop the trade was opened with| (R)
    current_sl  the stop the position carries now
    bid / ask   the live quote (a BUY is closed at the bid, a SELL at the ask)
    """
    out = {'move': False, 'sl': 0.0, 'reason': '', 'need': 0.0, 'favour': 0.0}
    if settings.get('mode') not in ('rr', 'percent'):
        out['reason'] = 'breakeven is off'
        return out
    buy = str(side).upper() == 'BUY'
    entry, risk = number(entry), abs(number(risk))
    if entry <= 0 or risk <= 0:
        out['reason'] = 'the trade has no entry price / stop to measure its risk'
        return out
    price = number(bid) if buy else number(ask)          # the price the position closes at
    if price <= 0:
        out['reason'] = 'no live quote'
        return out
    favour = (price - entry) if buy else (entry - price)
    need = trigger(settings, entry, risk)
    out['need'], out['favour'] = round(need, 8), round(favour, 8)
    if need <= 0:
        out['reason'] = 'the breakeven trigger is zero'
        return out
    if favour + 1e-12 < need:
        out['reason'] = 'not yet: %.5g of the %.5g needed' % (favour, need)
        return out
    sl = number(current_sl)
    if sl > 0 and ((buy and sl >= entry - 1e-12) or (not buy and sl <= entry + 1e-12)):
        out['sl'] = sl
        out['reason'] = 'the stop is already at breakeven or better'
        return out
    # The broker refuses a stop closer to the closing price than its own minimum
    # (SYMBOL_TRADE_STOPS_LEVEL -> 10016 Invalid stops), measured from Bid for a BUY and
    # from Ask for a SELL.  Say so instead of sending a request that cannot land.
    gap = abs(price - entry)
    need_gap = number(stops_level) * number(point)
    if need_gap > 0 and gap + 1e-12 < need_gap:
        out['reason'] = ('the entry is %.4f from the price and the broker needs at least %.4f, '
                         'so a stop there would be refused as Invalid stops' % (gap, need_gap))
        return out
    out.update(move=True, sl=entry,
               reason='price moved %.5g in favour (trigger %.5g): stop to breakeven' % (favour, need))
    return out


def side_of(position):
    """'BUY' / 'SELL' from a position's MT5 type (0 = BUY, 1 = SELL)."""
    return 'BUY' if int(number(getattr(position, 'type', 0))) == 0 else 'SELL'


def stops_level_of(mt5, symbol):
    """(trade_stops_level, point) for the symbol, or (0, 0) when the link cannot say."""
    try:
        info = mt5.symbol_info(symbol)
    except Exception:                                      # noqa: BLE001
        info = None
    if info is None:
        return 0.0, 0.0
    get = (lambda k, d=0.0: number(info.get(k, d), d)) if isinstance(info, dict) else \
          (lambda k, d=0.0: number(getattr(info, k, d), d))
    return get('trade_stops_level'), get('point')


def set_stop(mt5, ticket, symbol, sl, tp):
    """Send TRADE_ACTION_SLTP (same request for the local bindings and the MCP link).

    Returns (ok, retcode, comment).  Both transports answer with a retcode; 10009 is DONE.
    """
    try:
        request = {'action': getattr(mt5, 'TRADE_ACTION_SLTP', 6), 'symbol': symbol,
                   'position': int(ticket), 'sl': float(sl), 'tp': float(tp or 0.0)}
        result = mt5.order_send(request)
    except Exception as exc:                               # noqa: BLE001
        while getattr(exc, 'exceptions', ()):
            exc = exc.exceptions[0]
        return False, None, str(exc) or type(exc).__name__
    if result is None:
        return False, None, 'the link returned no answer'
    code = getattr(result, 'retcode', None)
    done = getattr(mt5, 'TRADE_RETCODE_DONE', 10009)
    return code == done, code, str(getattr(result, 'comment', '') or '')


def position_of(mt5, ticket):
    """The live position with this ticket, or None when it is no longer open."""
    for pos in (mt5.positions_get() or ()):
        if int(number(getattr(pos, 'ticket', 0))) == int(ticket):
            return pos
    return None


def cycle(desk, link=None, now=None):
    """One breakeven pass over the trades this dashboard opened.

    Returns the list of actions taken (also appended to desk.be_log).  Never raises for
    a transport problem: the reason is logged and the next pass tries again.
    """
    with desk.lock:
        settings = cleaned(desk.settings.get('breakeven'))
        trades = [dict(t) for t in desk.trades
                  if t.get('ticket') and not t.get('be_done') and not t.get('be_closed')]
    if settings.get('mode') not in ('rr', 'percent') or not trades:
        return []
    try:
        if link is None:
            import tickets
            link = tickets.mt5_link()
        positions = list(link.positions_get() or ())
    except Exception as exc:                               # noqa: BLE001
        _log(desk, dict(time=int(now or time.time()), ticket=None, symbol='', ok=False,
                        reasons=['breakeven: %s' % _reason(exc)]))
        return []
    by_ticket = {int(number(getattr(p, 'ticket', 0))): p for p in positions}
    actions = []
    for trade in trades:
        ticket = int(trade['ticket'])
        position = by_ticket.get(ticket)
        if position is None:
            with desk.lock:
                for row in desk.trades:
                    if row.get('ticket') == trade.get('ticket'):
                        row['be_closed'] = True          # gone: closed or never filled
            continue
        symbol = str(getattr(position, 'symbol', '') or trade.get('symbol') or '')
        side = side_of(position)
        entry = number(getattr(position, 'price_open', 0)) or number(trade.get('entry'))
        risk = abs(entry - number(trade.get('sl')))
        try:
            tick = link.symbol_info_tick(symbol)
        except Exception:                                  # noqa: BLE001
            tick = None
        bid = number(getattr(tick, 'bid', 0)) if tick is not None else 0.0
        ask = number(getattr(tick, 'ask', 0)) if tick is not None else 0.0
        stops_level, point = stops_level_of(link, symbol)
        verdict = decide(side, entry, risk, getattr(position, 'sl', 0.0), bid, ask,
                         settings, stops_level, point)
        if not verdict['move']:
            continue
        ok, code, comment = set_stop(link, ticket, symbol, verdict['sl'],
                                     number(getattr(position, 'tp', 0)))
        verified = False
        if ok:
            seen = position_of(link, ticket)
            verified = seen is not None and abs(number(getattr(seen, 'sl', 0)) - verdict['sl']) < 1e-6
        action = dict(time=int(now or time.time()), ticket=ticket, symbol=symbol, side=side,
                      entry=round(entry, 6), sl=round(verdict['sl'], 6), ok=bool(ok and verified),
                      retcode=code, comment=comment, why=verdict['reason'])
        if action['ok']:
            with desk.lock:
                for row in desk.trades:
                    if row.get('ticket') == trade.get('ticket'):
                        row['be_done'] = True
                        row['be_sl'] = action['sl']
                        row['be_time'] = action['time']
        else:
            action['why'] = '%s - the broker did not accept it (%s %s)' % (
                verdict['reason'], code if code is not None else 'no retcode', comment or 'no comment')
        _log(desk, action)
        if action['ok']:
            with desk.lock:
                desk.save()          # the moved stop and the log entry, in one write
        actions.append(action)
    return actions


def _reason(exc):
    while getattr(exc, 'exceptions', ()):
        exc = exc.exceptions[0]
    return str(exc) or type(exc).__name__


def _log(desk, action):
    with desk.lock:
        desk.be_log.insert(0, action)
        desk.be_log = desk.be_log[:100]
