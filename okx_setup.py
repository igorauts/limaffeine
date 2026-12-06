#!/usr/bin/env python3
"""Interactive wizard for NEW OKX USDT linear SWAP bots; GET-only."""
import argparse
import base64
import curses
import hashlib
import hmac
import json
import os
import shutil
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP
from pathlib import Path

from okx_version import ENGINE_VERSION as VER
from okx_manager_version import RELEASE_VERSION as MANAGER_RELEASE_VERSION
from okx_contracts import validate_spec
from okx_source_attestation import verify_bundle
BASE=Path(__file__).resolve().parent




def ticker_24h_range(ticker):
    """Informational rolling-24h trading high/low from same OKX BID snapshot.

    Invalid or absent fields are NOT used as guidance; core BID check remains
    authoritative. No new API calls and no impact on strategy validation.
    """
    try:
        low, high = D(ticker['low24h']), D(ticker['high24h'])
    except (ValueError, KeyError, TypeError):
        return None, None
    if low <= 0 or high <= 0 or low > high:
        return None, None
    return low, high


def suggest_bot_name(coin, existing=()):
    """Suggest btc0766-like names from the *current manager* release version.

    Do not hardcode version digits, preserve manual editing, and avoid names
    already registered in the manager (case-insensitive).
    """
    version = str(MANAGER_RELEASE_VERSION)
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
        raise ValueError('Некорректная версия менеджера для имени бота')
    suffix = ''.join(version.split('.'))
    base = str(coin).strip().lower()
    if not re.fullmatch(r'[a-z0-9]{1,32}', base):
        raise ValueError('Некорректный тикер для имени бота')
    taken = {str(name).casefold() for name in existing}
    for n in range(1, 10001):
        index = '' if n == 1 else f'-{n}'
        available = 20 - len(suffix) - len(index)
        if available < 1:
            break
        proposal = base[:available] + suffix + index
        if 3 <= len(proposal) <= 20 and proposal.casefold() not in taken:
            return proposal
    raise ValueError('Не удалось подобрать свободное имя бота')

def D(s):
    try:
        x=Decimal(str(s).replace(',','.').strip())
    except (ValueError,InvalidOperation):
        raise ValueError('Введите число, например 0.25.') from None
    if not x.is_finite():
        raise ValueError('Введите конечное число, например 0.25.')
    return x


def as_string(x):
    return format(x,'f')


def to_tick_up(x,tick):
    if tick<=0:raise ValueError('Некорректный шаг цены OKX')
    return (x/tick).to_integral_value(rounding=ROUND_CEILING)*tick


def fee_break_even(price,maker_commission):
    """Exact ΔP for BUY maker + SELL maker; fee rate is nonnegative cost."""
    if price<=0 or maker_commission<0 or maker_commission>=1:
        raise ValueError('Некорректная цена или комиссия')
    return price*(maker_commission*2)/(1-maker_commission)


def capital(top,step,max_grids,buy_qty):
    low=top-step*(max_grids-1)
    if top<=0 or low<=0:raise ValueError('Нижняя цена полной сетки должна быть > 0.')
    max_position=buy_qty*max_grids
    return low,max_position,max_position*(top+low)/2


def validate_numeric(key,s,ctx):
    if not s.strip(): raise ValueError('Значение не указано. Введите число.')
    x=D(s)
    tick=ctx['tick']; coin=ctx['coin']; lot=ctx['lot']; ct=ctx['ct']
    if key=='step':
        if x<tick:raise ValueError(f'Минимальный GRID STEP: ${tick}.')
        if x%tick:raise ValueError(f'GRID STEP должен быть кратен ${tick}.')
    elif key=='tp':
        min_tp=ctx['min_tp']
        if x<min_tp:raise ValueError(f'Минимальный TP с запасом 20%: ${min_tp}.')
        if x%tick:raise ValueError(f'TP должен быть кратен ${tick}.')
    elif key=='grids':
        if x!=x.to_integral_value() or not 1<=x<=500:
            raise ValueError('Введите целое количество гридов: 1–500.')
    elif key=='qty':
        min_qty=ctx['min_contracts']*ct
        qty_step=lot*ct
        if x<min_qty:raise ValueError(f'Минимальный BUY: {min_qty} {coin}.')
        if (x/ct)%lot:raise ValueError(f'BUY должен быть кратен {qty_step} {coin}.')
    elif key=='buys':
        hi=min(25,int(ctx['grids']))
        if x!=x.to_integral_value() or not 1<=x<=hi:
            raise ValueError(f'Введите целое число следящих BUY: 1–{hi}.')
    elif key=='real_tp':
        if x!=x.to_integral_value() or not 1<=x<=25:
            raise ValueError('Количество базовых реальных TP: 1–25.')
    elif key in ('buy_buf','buy_protect','tp_buf'):
        raise ValueError('Служебные буферы и защита BUY фиксированы.')
    elif key=='upper':
        if x<0:raise ValueError('Верхняя граница не может быть отрицательной.')
        if x and x%tick:raise ValueError(f'Верхняя граница должна быть кратна ${tick}.')
        ref=x if x else ctx['price']
        # Full 1x grid must make mathematical sense from the chosen anchor.
        capital(ref,ctx['step'],int(ctx['grids']),ctx['qty'])
    else:
        raise ValueError('Неизвестное поле')
    return x


def okx_req(path,env=None,params=None):
    params=params or {}
    tail=path+('?' + urllib.parse.urlencode(params) if params else '')
    headers={'User-Agent':'curl/8.5.0','Content-Type':'application/json'}
    if env:
        ts=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
        sig=base64.b64encode(hmac.new(env['OKX_API_SECRET'].encode(),
            (ts+'GET'+tail).encode(),hashlib.sha256).digest()).decode()
        headers.update({'OK-ACCESS-KEY':env['OKX_API_KEY'],
            'OK-ACCESS-SIGN':sig,'OK-ACCESS-TIMESTAMP':ts,
            'OK-ACCESS-PASSPHRASE':env['OKX_API_PASSPHRASE']})
    req=urllib.request.Request('https://www.okx.com'+tail,headers=headers)
    with urllib.request.urlopen(req,timeout=15) as res:
        obj=json.load(res)
    if obj.get('code')!='0':
        raise RuntimeError(f'OKX API {obj.get("code")}: {obj.get("msg")}')
    return obj.get('data') or []


def read_env(p):
    from limaffeine_credentials import load_account
    return load_account(p), None


def load_contract(coin,env):
    inst=f'{coin}-USDT-SWAP'
    instruments=okx_req('/api/v5/public/instruments',params={'instType':'SWAP','instId':inst})
    if len(instruments)!=1:raise RuntimeError('Спецификация контракта отсутствует')
    spec=instruments[0]
    contract_rule_type(spec)  # unknown rule types fail closed
    try: validate_spec(inst, spec)
    except ValueError as exc: raise RuntimeError(str(exc)) from exc
    tick,ct,lot,minimum=[D(spec[k]) for k in ('tickSz','ctVal','lotSz','minSz')]
    if any(x<=0 for x in (tick,ct,lot,minimum)):
        raise RuntimeError('Некорректные размеры контракта OKX')
    tickers=okx_req('/api/v5/market/ticker',params={'instId':inst})
    if len(tickers)!=1:raise RuntimeError('Текущая цена отсутствует')
    price=D(tickers[0]['bidPx'])
    day_low_24h,day_high_24h=ticker_24h_range(tickers[0])
    if price<=0:raise RuntimeError('Неверный BID')
    # For SWAP, OKX fee lookup must be scoped to the instrument family.
    family=spec.get('instFamily') or f'{coin}-USDT'
    fees=okx_req('/api/v5/account/trade-fee',env=env,
                 params={'instType':'SWAP','instFamily':family})
    if len(fees)!=1:raise RuntimeError('Не удалось узнать VIP комиссии')
    fee=fees[0]
    groups=fee.get('feeGroup') or []
    group_id=str(spec.get('groupId') or '')
    if group_id and groups:
        matching=[g for g in groups if str(g.get('groupId'))==group_id]
        if len(matching)!=1:raise RuntimeError('Не удалось найти торговую feeGroup')
        tier=matching[0]
    elif len(groups)==1:
        tier=groups[0]
    elif len(groups)>1:
        # Better to STOP than use an incorrect VIP fee for breakeven.
        raise RuntimeError('OKX returned multiple feeGroups without a matching groupId')
    else:
        tier=fee
    maker_raw=tier.get('maker')
    taker_raw=tier.get('taker')
    if maker_raw in (None,'') or taker_raw in (None,''):
        raise RuntimeError('Отсутствует актуальная VIP комиссия maker/taker')
    # OKX trade-fee convention: NEGATIVE = commission, POSITIVE = rebate.
    maker,taker=-D(maker_raw),-D(taker_raw)
    if maker>=1 or taker>=1:
        raise RuntimeError('Некорректный размер комиссии')
    min_qty=minimum*ct
    break_even=to_tick_up(fee_break_even(price,max(Decimal(0),maker)),tick)
    min_tp=max(tick,to_tick_up(fee_break_even(price,max(Decimal(0),maker))*Decimal('1.2'),tick))
    return {'coin':coin,'instrument':inst,'price':price,'tick':tick,
        'ct':ct,'lot':lot,'min_contracts':minimum,'min_qty':min_qty,
        'maker':maker,'taker':taker,'fee_level':fee.get('level','—'),
        'break_even':break_even,'min_tp':min_tp,'inst_family':family,
        'spec':spec,'day_low_24h':day_low_24h,'day_high_24h':day_high_24h}


def percentage(distance, price):
    if not price or price <= 0:
        return 'н/д'
    return f'{distance / price * 100:.4f}%'


def grid_projection(price, step, levels, qty):
    """Illustration only: fill N equally spaced BUYs below setup BID.

    No upper boundary and no future grid re-anchoring is assumed.
    """
    levels = int(levels)
    if price <= 0 or step <= 0 or qty <= 0 or levels < 1:
        raise ValueError('Недостаточно параметров')
    bottom = price - step * levels
    if bottom <= 0:
        raise ValueError('Расчётная нижняя цена неположительна')
    units = qty * levels
    spent = qty * (price * levels - step * levels * (levels + 1) / 2)
    nominal = units * bottom
    return {'bottom':bottom, 'depth':step*levels/price*100,
            'units':units, 'spent':spent, 'nominal':nominal,
            'floating':nominal-spent}


def tp_reference_rows(ctx):
    bid,tick=ctx['price'],ctx['tick']
    output=[]
    for pct in ('0.08','0.12','0.2','0.3','0.5'):
        distance=to_tick_up(bid*Decimal(pct)/100,tick)
        output.append((pct,distance,percentage(distance,bid)))
    return output


def tp_estimated_net(ctx, distance, qty):
    """Illustrative single fully-filled maker BUY+SELL at displayed BID."""
    bid,fee=ctx['price'],ctx['maker']
    return qty*(distance - fee*bid - fee*(bid+distance))


def signed_usd(value, places=6):
    """Financial display sign BEFORE currency, e.g. +$0.012300."""
    x = D(value)
    if x > 0:
        return f'+${x:,.{places}f}'
    if x < 0:
        return f'−${-x:,.{places}f}'
    return f'$0.{"0" * places}' if places else '$0'


def _suggested_step(ctx):
    return to_tick_up(ctx['price'] * Decimal('0.002'), ctx['tick'])


def lines_for(key, ctx, input_value=''):
    c=ctx['coin'];price=ctx['price'];tick=ctx['tick']
    # Keep every preview row visible before the very first keystroke.
    try:
        candidate=D(input_value) if input_value.strip() else Decimal(0)
    except ValueError:
        candidate=Decimal(0)
    head=[f'Текущий BID: ${as_string(price)} (снимок при открытии мастера)']
    if key=='step':
        return ['Укажите расстояние между GRID-уровнями.', '', *head,
                f'Минимум и шаг: ${as_string(tick)}', '',
                f'GRID STEP: {percentage(candidate,price)} от BID', '',
                f'Например: ${as_string(_suggested_step(ctx))}', '',
                'GRID STEP (USDT):']
    if key=='grids':
        rows=['Укажите количество GRID-уровней (1–500).', '', *head,
              f'GRID STEP: ${as_string(ctx["step"])} ({percentage(ctx["step"],price)})', '']
        if candidate >= 0 and candidate == candidate.to_integral_value():
            bottom=price-ctx['step']*candidate
            rows.extend([f'Покрытие вниз: {percentage(ctx["step"]*candidate,price)}',
                         f'Низ сетки: ${as_string(bottom)}' if bottom>0
                         else 'Низ сетки: ниже нуля — недопустимо', ''])
        else:
            rows.extend(['Покрытие вниз: —', 'Низ сетки: —', ''])
        return rows+['Например: 100', '', 'Количество гридов:']
    if key=='qty':
        rows=['Укажите размер одного BUY-ордера.', '', *head,
              f'GRID: {int(ctx["grids"])} уровней × ${as_string(ctx["step"])}',
              f'Минимум: {as_string(ctx["min_qty"])} {c}',
              f'Шаг количества: {as_string(ctx["lot"]*ctx["ct"])} {c}', '',
              f'Номинал одного ордера при текущем BID: ≈ ${candidate*price:,.4f}', '',
              'РАСЧЁТ ПОЛНОГО ЗАПОЛНЕНИЯ СЕТКИ']
        try:
            if candidate>0:
                proj=grid_projection(price,ctx['step'],ctx['grids'],candidate)
                pct=proj['floating']/proj['spent']*100
            else:
                # Still validate geometry even though an empty amount previews zero.
                grid_projection(price,ctx['step'],ctx['grids'],Decimal(1))
                proj={'units':Decimal(0),'spent':Decimal(0),'nominal':Decimal(0),
                      'floating':Decimal(0)}
                pct=Decimal(0)
            rows += [f'Максимальная позиция: {as_string(proj["units"])} {c}',
                     f'Сумма всех BUY: ${proj["spent"]:,.2f}',
                     f'Номинал на нижней цене: ${proj["nominal"]:,.2f}',
                     f'Плавающий убыток на дне сетки: {signed_usd(proj["floating"],2)} ({pct:.2f}%)', '']
        except ValueError:
            rows.extend(['Диапазон сетки достигает нулевой цены: расчёт невозможен', ''])
        return rows+['Размер BUY ('+c+'):']
    if key=='tp':
        references=tp_reference_rows(ctx)
        width=max(len(as_string(d)) for _,d,_ in references)
        rows=['Укажите расстояние TAKE PROFIT.', '', *head,
              f'Шаг изменения: ${as_string(tick)}', '',
              'Например:', f'{"Цель":<10} {"Шаг":<{width+2}} От BID']
        for pct,distance,actual in references:
            rows.append(f'{pct+"% →":<10} ${as_string(distance):<{width+1}} {actual:>9}')
        net=tp_estimated_net(ctx,candidate,ctx['qty'])
        rows.extend(['',f'TAKE PROFIT: {percentage(candidate,price)} от BID',
                     f'Профит с одной сделки: {signed_usd(net)}', '',
                     'TAKE PROFIT (USDT):'])
        return rows
    if key=='buys':return [
        'Укажите количество следящих BUY LIMIT.', '',
        'Минимум: 1', f'Максимум: {min(25,int(ctx["grids"]))}', '',
        f'Например: {min(25,int(ctx["grids"]))}', '', 'Количество BUY LIMIT:']
    if key=='real_tp':return [
        'Укажите количество реальных TP на бирже.', '',
        'Минимум: 1','Максимум: 25','',
        'Например: 25','', 'Базовых реальных TP:']
    if key=='upper':
        x1=to_tick_up(price*Decimal('1.10'),tick)
        x2=to_tick_up(price*Decimal('1.15'),tick)
        day_low=ctx.get('day_low_24h')
        day_high=ctx.get('day_high_24h')
        day_line=(f'24ч минимум / максимум OKX: ${as_string(day_low)} – ${as_string(day_high)}'
                  if day_low is not None and day_high is not None
                  else '24ч диапазон: нет корректных данных OKX')
        return [
            'Укажите верхнюю границу сетки.', '',
            f'Текущая цена: ${price}',
            day_line,
            f'Ориентир +10–15%: ${x1}–${x2}', '',
            'Ниже BID — новые BUY только после снижения.',
            '0 — без ограничения.', '',
            f'Например: {x2}', '',
            'Верхняя граница (USDT):']
    raise ValueError('Unknown wizard screen')


def validate_name(raw, existing=()):
    name=raw.strip()
    if not (3<=len(name)<=20):
        raise ValueError('Название: от 3 до 20 символов.')
    if any(not ch.isprintable() or ch in '/\\' for ch in name):
        raise ValueError('Название не должно содержать / или обратную косую черту.')
    if name.casefold() in {x.casefold() for x in existing}:
        raise ValueError('Бот с таким названием уже существует. Выберите другое.')
    return name


def name_input(stdscr,title,existing, initial=''):
    value=str(initial);error=''
    while True:
        y=screen(stdscr,title,[
            'Как назовём бота?', '',
            'По этому имени можно будет смотреть статистику,',
            'запускать и останавливать бота.', '',
            f'Предложенное имя: {initial or "—"}',
            'Enter — принять или измените имя вручную.', '',
            'Название бота:'],
            foot='Enter — сохранить имя    Esc — назад',error=error)
        put(stdscr,y,value+'█')
        stdscr.refresh()
        ch=stdscr.get_wch()
        if ch=='\x1b':return None
        if ch in ('\n','\r',curses.KEY_ENTER):
            try:return validate_name(value,existing)
            except ValueError as exc:
                error=str(exc);continue
        if ch in ('\b','\x7f',curses.KEY_BACKSPACE,127):
            value=value[:-1];continue
        if isinstance(ch,str) and ch.isprintable() and len(value)<20:
            value+=ch


def report(ctx):
    c=ctx['coin']; price=ctx['price']; upper=ctx['upper']
    reference=upper if upper else price
    lo,position,cap=capital(reference,ctx['step'],int(ctx['grids']),ctx['qty'])
    profit=tp_estimated_net(ctx,ctx['tp'],ctx['qty'])
    return [
        f'Актив:                         {c}' + (f' — {contract_full_name(ctx["spec"])}' if contract_full_name(ctx["spec"]) else ''),
        f'Контракт:                      {ctx["instrument"]}',
        f'Имя бота:                      {ctx.get("name","—")}',
        f'Текущий BID:                   ${price}', '',
        f'GRID STEP:                     ${ctx["step"]} ({percentage(ctx["step"],price)})',
        f'TAKE PROFIT:                   ${ctx["tp"]} ({percentage(ctx["tp"],price)})',
        f'Размер BUY:                    {ctx["qty"]} {c} (≈ ${ctx["qty"]*price:,.2f})',
        f'Профит с одной сделки:        {signed_usd(profit)}', '',
        f'Максимум гридов:               {int(ctx["grids"])}',
        f'Активных BUY LIMIT:            {int(ctx["buys"])} (макс. {int(ctx["buys"])+5})',
        f'Реальных SELL TP:              {int(ctx["real_tp"])} (макс. {int(ctx["real_tp"])+int(ctx["buys"])+5})',
        f'Верхняя граница:               {"Без ограничения" if not upper else "$"+str(upper)}',
        '-----------------------------------------------',
        f'Максимальная позиция:          {position} {c}',
        f'Диапазон полной сетки:        ${reference} → ${lo}',
        f'Расчётный капитал 1x:         ${cap.quantize(Decimal("0.01"),rounding=ROUND_HALF_UP):,.2f}',
        '-----------------------------------------------',
        'LONG  |  CROSS',
    ]


# Single palette for all interactive manager screens. No global color changes.
BRAND_NAME = 'Limaffeine'
TILE_NUMBER = '512'
TAGLINE_SHORT = 'The Missing Element'
ENGINE_LINE = 'Volatility Extraction Engine · Every Drip Matters'
ENGINE_LINE_SHORT = 'Every Drip Matters'
PALETTE = {'copper':180, 'charcoal':234, 'light':254, 'muted':246,
           'selection':22, 'selected_text':255, 'positive':77,
           'negative':167, 'warning':214}


def _brand_attributes():
    """Return semantic attributes; fall back safely outside curses/NO_COLOR."""
    attrs = dict(copper=curses.A_BOLD, light=curses.A_NORMAL,
                 muted=curses.A_DIM, selected=curses.A_REVERSE,
                 tile=curses.A_REVERSE, positive=curses.A_BOLD,
                 negative=curses.A_BOLD, warning=curses.A_BOLD)
    try:
        if 'NO_COLOR' in os.environ or not curses.has_colors():
            return attrs
        curses.start_color()
        try:
            curses.use_default_colors()
            bg=-1
        except curses.error:
            bg=curses.COLOR_BLACK
        if curses.COLORS >= 256:
            colors = [(180,bg),(254,bg),(246,bg),(255,22),(234,180),
                      (77,bg),(167,bg),(214,bg)]
        else:
            colors = [(curses.COLOR_YELLOW,bg),(curses.COLOR_WHITE,bg),
                      (curses.COLOR_WHITE,bg),(curses.COLOR_BLACK,curses.COLOR_GREEN),
                      (curses.COLOR_YELLOW,bg),(curses.COLOR_GREEN,bg),
                      (curses.COLOR_RED,bg),(curses.COLOR_YELLOW,bg)]
        for i,(role,(fg,background)) in enumerate(zip(attrs,colors),1):
            if i >= curses.COLOR_PAIRS:
                continue
            try:
                curses.init_pair(i,fg,background)
                attr=curses.color_pair(i)
                if role in ('copper','selected','positive','negative','warning'):
                    attr |= curses.A_BOLD
                if role=='tile' and curses.COLORS < 256:
                    attr |= curses.A_REVERSE
                if role=='muted' and curses.COLORS < 256:
                    attr |= curses.A_DIM
                attrs[role]=attr
            except (curses.error,ValueError):
                pass
    except (curses.error,ValueError,AttributeError):
        pass
    return attrs


def setup_colors():
    return _brand_attributes()


def cell_width(ch):
    if unicodedata.combining(ch) or unicodedata.category(ch) in ('Mn','Me','Cf'):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ('W','F') else 1


def text_width(text):
    return sum(cell_width(ch) for ch in str(text))


def clip_cells(text, limit):
    out=[]; used=0
    for ch in str(text).expandtabs(4):
        if unicodedata.category(ch) in ('Cc','Cs'):
            ch='?'
        n=cell_width(ch)
        if used+n>limit:break
        out.append(ch);used+=n
    return ''.join(out)


def draw(scr,y,x,text,attr=0,limit=None):
    h,w=scr.getmaxyx()
    if not (0<=y<h and 0<=x<w-1):return
    room=w-1-x if limit is None else min(limit,w-1-x)
    if room<=0:return
    text=clip_cells(text,room)
    try:
        scr.addnstr(y,x,text,len(text),attr)
    except (curses.error,ValueError):
        pass


def selected_row(scr,y,x,text,attrs,limit=None):
    _,w=scr.getmaxyx()
    room=max(0,w-1-x if limit is None else min(limit,w-1-x))
    label=clip_cells(text,room)
    draw(scr,y,x,label+' '*max(0,room-text_width(label)),attrs['selected'],room)


def line_role(line):
    text=str(line).strip(); low=text.lower()
    if text.startswith(('🔴','❌','ОШИБКА','Ошибка','ERROR','PANIC ALL')) or 'недопустим' in low:
        return 'negative'
    if text.startswith(('⚠','🟡','⏳','WARNING')) or any(x in low for x in ('устарел','не подтвержд','нет данных','ниже нуля','нет полной актуальной сверки','база недоступна','неполная история','последний доступный снимок','ещё не обновлялся')):
        return 'warning'
    if text.startswith(('✅','🟢')):
        return 'positive'
    if text.startswith(('ОТКРЫТЫЕ ПОЗИЦИИ', 'ИСТОРИЧЕСКАЯ СТАТИСТИКА', 'РАСЧЁТ ','GRID STEP (','TAKE PROFIT (','Размер BUY (','Средний темп GRID:')):
        return 'copper'
    if text and all(ch in '─═━-=' for ch in text):return 'copper'
    return 'light'


def color_of(line):
    return _brand_attributes()[line_role(line)]


def paint_line(scr,y,x,line,attrs,limit=None,*,stats=False):
    """Presentation only: never infer a financial result or change report text."""
    line=str(line)
    funding=re.match(r'^FUNDING: ([+−-])([0-9]+\.[0-9]{6}), ',line) if stats else None
    if funding:
        prefix='FUNDING: '
        sign,magnitude=funding.groups()
        role=('warning' if line_role(line)=='warning' else 'muted' if not any(c in '123456789' for c in magnitude)
              else 'positive' if sign=='+' else 'negative')
        draw(scr,y,x,prefix+'● '+line[len(prefix):],attrs[line_role(line)],limit)
        if (limit is None or limit>len(prefix)) and x+len(prefix)<scr.getmaxyx()[1]-1:
            draw(scr,y,x+len(prefix),'●',attrs[role],1)
        return
    role=line_role(line)
    signed_labels=('GRID PROFIT:', 'ИТОГОВЫЙ PnL:', 'Floating PnL:',
                   'Прибыль за последние 24ч:', 'Профит с одной сделки:', 'Макс. просадка:')
    stripped=line.lstrip()
    if role=='light' and stripped.startswith(signed_labels):
        i=line.index(':')+1; prefix=line[:i]; rest=line[i:]
        match=re.match(r'\s*([+−-])\$([\d,.]+)',rest)
        sign_role='light'
        if match and any(c in '123456789' for c in match[2]):
            sign_role='positive' if match[1]=='+' else 'negative'
        draw(scr,y,x,prefix,attrs['copper'] if stripped.startswith(('GRID PROFIT:','ИТОГОВЫЙ PnL:')) else attrs['muted'],limit)
        n=text_width(prefix)
        draw(scr,y,x+n,rest,attrs[sign_role],None if limit is None else limit-n)
        return
    draw(scr,y,x,line,attrs[role],limit)


def put(stdscr,y,text,attribute=0):
    if attribute:
        draw(stdscr,y,2,text,attribute)
    else:
        paint_line(stdscr,y,2,text,_brand_attributes())


def compact_header(scr,title,attrs):
    h,w=scr.getmaxyx()
    if h<3:return 0
    label=title if title.startswith(BRAND_NAME) else BRAND_NAME+' · '+title
    if w>=40:
        draw(scr,0,1,' Lm ',attrs['tile'])
        draw(scr,0,6,label,attrs['copper'])
    else:draw(scr,0,1,label,attrs['copper'])
    draw(scr,1,1,'─'*max(0,w-2),attrs['copper'])
    return 2


def screen(stdscr,title,body,foot='',error=''):
    attrs=_brand_attributes();stdscr.erase()
    h,w=stdscr.getmaxyx()
    compact_header(stdscr,title,attrs)
    # Keep the existing form/input row contract. Reserve visible input, error and footer.
    available=max(0,h-6)
    if len(body)>available:
        body=[line for line in body if line]
        if len(body)>available:
            body=(body[:1]+['… увеличьте окно терминала']+body[-(available-2):] if available>=3 else body[-available:] if available else [])
    for i,line in enumerate(body):paint_line(stdscr,3+i,2,line,attrs)
    y=min(3+len(body),max(0,h-3))
    if error:draw(stdscr,min(y+1,h-2),2,'Ошибка: '+error,attrs['negative'])
    if foot:draw(stdscr,h-1,2,foot,attrs['muted'])
    stdscr.refresh()
    return y


def _main_header(scr,attrs):
    h,w=scr.getmaxyx()
    version=MANAGER_RELEASE_VERSION
    if h>=22 and w>=72:
        tile_width=22; x=27; first=3; start=10
        tile=[' '+TILE_NUMBER,'','    █','    █    █▀▀█▀▀█','    █▄▄▄ █  █  █','',
              '    '+BRAND_NAME,'    ['+version+']']
    elif h>=12 and w>=40:
        tile_width=11;x=16;first=1;start=5
        tile=[' '+TILE_NUMBER,'    Lm',' ['+version+']']
    else:
        draw(scr,0,2,'Lm · '+BRAND_NAME+' v'+version,attrs['copper'])
        return 2 if h>=5 else 1
    if any(text_width(row)>tile_width for row in tile) or text_width(BRAND_NAME+' v'+version)>w-1-x:
        draw(scr,0,2,'Lm · '+BRAND_NAME+' v'+version,attrs['copper'])
        return 2
    for y,row in enumerate(tile,1):
        draw(scr,y,2,row.ljust(tile_width),attrs['tile'],tile_width)
    draw(scr,first,x,BRAND_NAME,attrs['copper'])
    draw(scr,first,x+len(BRAND_NAME)+1,'v'+version,attrs['muted'])
    if text_width(TAGLINE_SHORT)<=w-1-x:
        draw(scr,first+1,x,TAGLINE_SHORT,attrs['light'])
    for line in (ENGINE_LINE,ENGINE_LINE_SHORT):
        if text_width(line)<=w-1-x:
            draw(scr,first+2,x,line,attrs['muted']);break
    draw(scr,start-1,2,'─'*max(0,w-4),attrs['copper'])
    return start


def _brand_menu_screen(stdscr,title,choices,idx,attributes,*,branded=True,body=(),body_scroll=0,summary=()):
    attrs=attributes;h,w=stdscr.getmaxyx();stdscr.erase()
    if h<4 or w<8:
        stdscr.refresh();return 0
    start=_main_header(stdscr,attrs) if branded else compact_header(stdscr,title,attrs)+1
    footer=h-1
    start=min(start,footer-1)
    # Preview is scrollable separately; never hide the current selection behind it.
    body=list(body or [])
    preview_room=min(len(body),max(0,footer-start-min(len(choices),3)-1))
    body_max=max(0,len(body)-preview_room)
    body_scroll=min(max(0,body_scroll),body_max)
    for row,line in enumerate(body[body_scroll:body_scroll+preview_room],start):
        paint_line(stdscr,row,2,line,attrs)
    start+=preview_room+bool(preview_room)
    capacity=max(1,footer-start)
    panel_width=max(34,max((text_width(line)+4 for line in summary),default=0))
    panel_x=w-panel_width-2
    use_panel=(branded and summary and w>=100 and capacity>=len(summary)+2
               and panel_x>=max(42,max((text_width(choice)+6 for choice in choices),default=0)))
    menu_width=panel_x-4 if use_panel else None
    if use_panel:
        border=attrs['copper']
        heading=' Система '
        draw(stdscr,start,panel_x,'┌'+heading+'─'*(panel_width-2-len(heading))+'┐',border)
        for n,line in enumerate(summary,1):
            y=start+n
            draw(stdscr,y,panel_x,'│',border,1)
            paint_line(stdscr,y,panel_x+2,line,attrs,panel_width-4)
            draw(stdscr,y,panel_x+panel_width-1,'│',border,1)
        draw(stdscr,start+len(summary)+1,panel_x,'└'+'─'*(panel_width-2)+'┘',border)
    offset=max(0,min(idx-capacity+1,len(choices)-capacity))
    for row,i in enumerate(range(offset,min(len(choices),offset+capacity)),start):
        if i==idx:selected_row(stdscr,row,2,'❯ '+choices[i],attrs,menu_width)
        else:paint_line(stdscr,row,2,'  '+choices[i],attrs,menu_width)
    foot='↑ ↓ — выбор · Enter · Esc'
    if offset or offset+capacity<len(choices):foot=f'{idx+1}/{len(choices)} · '+foot
    if body_max:foot=(f'PgUp/PgDn · {body_scroll+1}/{len(body)} · '+foot if preview_room else 'Увеличьте окно для просмотра данных · Esc')
    draw(stdscr,footer,2,foot,attrs['muted'])
    stdscr.refresh()
    return body_max


def menu(stdscr,title,choices,body=None,timed=False,*,branded=False,summary=()):
    idx=0;body_scroll=0;attributes=_brand_attributes()
    if timed:stdscr.timeout(1000)
    try:
        while True:
            content=body() if callable(body) else body
            body_max=_brand_menu_screen(stdscr,title,choices,idx,attributes,
                branded=branded,body=content,body_scroll=body_scroll,summary=summary)
            body_scroll=min(body_scroll,body_max)
            try:key=stdscr.get_wch()
            except curses.error:
                if timed:continue
                raise
            if key in (curses.KEY_UP,'k'):idx=(idx-1)%len(choices)
            elif key in (curses.KEY_DOWN,'j'):idx=(idx+1)%len(choices)
            elif key==curses.KEY_NPAGE:body_scroll=min(body_max,body_scroll+1)
            elif key==curses.KEY_PPAGE:body_scroll=max(0,body_scroll-1)
            elif key in ('\n','\r',curses.KEY_ENTER):
                h,w=stdscr.getmaxyx()
                if h>=4 and w>=8:return idx
            elif key=='\x1b':return None
    finally:
        if timed:stdscr.timeout(-1)


def numeric_input(stdscr,title,lines,validate,initial=''):
    value=str(initial);error=''
    replace_initial=bool(initial)
    while True:
        body=lines(value) if callable(lines) else lines
        visible=max(8,stdscr.getmaxyx()[0]-9)
        if len(body)>visible:
            # Remove decorative empty lines before ever hiding computed values.
            compact=[line for line in body if line]
            if len(compact)<=visible:
                body=compact
            else:
                body=compact[:2]+['… (увеличьте высоту терминала)']+compact[-(visible-3):]
        y=screen(stdscr,title,body,foot='Enter — подтвердить    Esc — назад',error=error)
        # Input line is rendered one line below label.
        put(stdscr,y,value+'█')
        stdscr.refresh()
        ch=stdscr.get_wch()
        if ch=='\x1b':return None
        if ch in ('\n','\r',curses.KEY_ENTER):
            try:return validate(value)
            except ValueError as exc:
                error=str(exc);continue
        if ch in ('\b','\x7f',curses.KEY_BACKSPACE,127):
            value='' if replace_initial else value[:-1]
            replace_initial=False
            continue
        if isinstance(ch,str) and ch in '0123456789-+.,' and len(value)<32:
            value=ch if replace_initial else value+ch
            replace_initial=False
        elif isinstance(ch,str) and ch.isprintable():
            error='Введите только число.'




def contract_rule_type(spec):
    """Fail closed when OKX does not classify its USDT-SWAP instrument."""
    if not isinstance(spec, dict):
        raise ValueError('Некорректная спецификация OKX')
    value = spec.get('ruleType')
    if value == 'normal':
        return 'normal'
    if value == 'pre_market':
        return 'pre_market'
    raise ValueError('OKX ruleType неизвестен: контракт недоступен для создания')


def confirm_pre_market(stdscr, coin):
    """An explicit risk acknowledgement is required after a fresh API GET."""
    answer = menu(stdscr, '⚠ ПРЕ-МАРКЕТ — ' + coin,
        ['ПОНИМАЮ РИСК — продолжить', 'Изменить тикер', 'Отмена'],
        ['Это PRE-MARKET perpetual OKX, а не обычная торговая пара.',
         'Возможны низкая ликвидность, резкие движения и делистинг.',
         'Подтверждение относится только к этому созданию.'])
    return answer

def available_usdt_swaps():
    """One public OKX snapshot; show only recognized rule types and engine-valid contracts."""
    rows = okx_req('/api/v5/public/instruments', params={'instType': 'SWAP'})
    if not isinstance(rows, list) or not rows:
        raise RuntimeError('OKX не вернул список SWAP-контрактов')
    valid = {}
    for spec in rows:
        if not isinstance(spec, dict):
            continue
        inst = spec.get('instId')
        try:
            coin = validate_spec(inst, spec)
            contract_rule_type(spec)
        except (ValueError, TypeError, KeyError):
            continue
        if coin in valid:
            raise RuntimeError('OKX вернул дубликат торговой пары: ' + coin)
        valid[coin] = spec
    if not any(contract_rule_type(spec) == 'normal' for spec in valid.values()):
        raise RuntimeError('Нет доступных обычных LIVE USDT-SWAP')
    return dict(sorted(valid.items()))


def normalize_ticker(raw):
    """Accept B, BTC, BTCUSDT, BTC-USDT, BTC-USDT-SWAP; reject other markets."""
    value = str(raw).strip().upper().replace(' ', '')
    for suffix in ('-USDT-SWAP', '-USDT', 'USDT'):
        if value.endswith(suffix):
            value = value[:-len(suffix)]
            break
    if not re.fullmatch(r'[A-Z0-9]{1,32}', value):
        raise ValueError('Введите 1–32 латинские буквы/цифры базового тикера')
    return value


def find_ticker_matches(catalog, text):
    needle = normalize_ticker(text)
    return [name for name in catalog if name.startswith(needle)]


def contract_full_name(spec):
    """OKX instruments usually lacks an asset's human-readable name."""
    for field in ('name', 'displayName', 'instName'):
        name = spec.get(field)
        if (isinstance(name, str) and 2 <= len(name) <= 72
                and all(ch.isprintable() for ch in name)):
            return name.strip()
    return ''


def ticker_text_input(stdscr, catalog, initial='', notice=''):
    value = str(initial)
    error = notice
    normal = {c:s for c,s in catalog.items() if contract_rule_type(s)=='normal'}
    while True:
        preview=[]
        if value:
            try:
                names=find_ticker_matches(normal,value)
                special=find_ticker_matches(catalog,value)
                pre_count=len(special)-len(names)
                preview=[f'Обычных совпадений: {len(names)}',
                         '  '+', '.join(names[:6])+(' …' if len(names)>6 else ''),
                         f'PRE-MARKET отдельно: {pre_count}']
            except ValueError:
                preview=['Проверьте формат тикера']
        y=screen(stdscr,'Limaffeine — поиск USDT-SWAP',[
            f'Обычных контрактов: {len(normal)} (LIVE / linear / USDT)',
            'Введите тикер или первые символы.',
            'Поддерживается: BTC, BTCUSDT, BTC-USDT-SWAP',
            '',*preview,'','Тикер:'],
            foot='Enter — найти    Esc — отмена',error=error)
        put(stdscr,y,value+'█')
        stdscr.refresh()
        ch=stdscr.get_wch()
        if ch=='\x1b':return None
        if ch in ('\n','\r',curses.KEY_ENTER):
            try:needle=normalize_ticker(value)
            except ValueError as exc:
                error=str(exc);continue
            if not any(c.startswith(needle) for c in catalog):
                error='В OKX нет подходящих LIVE USDT-SWAP';continue
            return needle
        if ch in ('\b','\x7f',curses.KEY_BACKSPACE,127):
            value=value[:-1];error=''
        elif isinstance(ch,str) and len(ch)==1 and ch.isascii() and ch.isprintable():
            if len(value)<48 and (ch.isalnum() or ch in '- '):
                value+=ch.upper();error=''
            else:error='Только латинские буквы, цифры и дефис'


def choose_ticker(stdscr, catalog):
    """Normal exact match wins; pre-market requires an additional explicit menu."""
    previous=''
    normal={c:s for c,s in catalog.items() if contract_rule_type(s)=='normal'}
    pre={c:s for c,s in catalog.items() if contract_rule_type(s)=='pre_market'}
    while True:
        text=ticker_text_input(stdscr,catalog,initial=previous)
        if text is None:return None
        previous=text
        matches=find_ticker_matches(normal,text)
        pre_matches=find_ticker_matches(pre,text)
        if text in normal:return text
        if len(matches)==1:return matches[0]
        page=0
        pre_only=False
        while True:
            source=pre_matches if pre_only else matches
            if not source and not pre_only:
                if not pre_matches:break
                pre_only=True
                source=pre_matches
            size=max(3,min(10,stdscr.getmaxyx()[0]-14))
            start=page*size
            visible=source[start:start+size]
            choices=[('⚠ PRE-MARKET ' if pre_only else '')+c+'-USDT-SWAP'
                     for c in visible]
            actions=[]
            if start+size<len(source):actions.append(('Следующая страница','next'))
            if page:actions.append(('Предыдущая страница','prev'))
            if pre_matches and not pre_only:
                actions.append((f'⚠ PRE-MARKET — показать {len(pre_matches)}','pre'))
            if pre_only:actions.append(('К обычным контрактам','normal'))
            actions.extend([('Уточнить поиск','edit'),('Назад','back')])
            answer=menu(stdscr,'Limaffeine — поиск «'+text+'»',
                        choices+[x[0] for x in actions],
                        [f'Варианты {start+1}–{start+len(visible)} из {len(source)}',
                         '⚠ PRE-MARKET — отдельная торговая категория' if pre_only else 'Обычные контракты'])
            if answer is None:break
            if answer<len(visible):
                picked=visible[answer]
                if not pre_only:return picked
                if menu(stdscr,'⚠ PRE-MARKET — '+picked,
                        ['Я понимаю риск — открыть карточку','Вернуться'],
                        ['Тонкий стакан и повышенный риск делистинга.'])==0:
                    return picked
                continue
            action=actions[answer-len(visible)][1]
            if action=='next':page+=1
            elif action=='prev':page-=1
            elif action=='pre':pre_only=True;page=0
            elif action=='normal':pre_only=False;page=0
            else:break


def contract_preview(ctx):
    coin=ctx['coin']
    rule=contract_rule_type(ctx['spec'])
    name=contract_full_name(ctx['spec'])
    rows=[f'Базовый актив: {coin}']
    if name:rows.append('Название: '+name)
    rows.extend([
        f'Пара: {ctx["instrument"]}  |  LIVE  |  USDT linear SWAP',
        ('⚠ PRE-MARKET — ПОВЫШЕННЫЙ РИСК' if rule=='pre_market'
         else 'Тип торгов: NORMAL'),
        f'BID: ${as_string(ctx["price"])}  (новый снимок OKX)', '',
        f'Шаг цены: ${as_string(ctx["tick"])}',
        f'Размер контракта: {as_string(ctx["ct"])} {coin}',
        f'Шаг лота: {as_string(ctx["lot"])} контр.',
        f'Мин. ордер: {as_string(ctx["min_contracts"])} контр. = {as_string(ctx["min_qty"])} {coin}',
        f'Мин. номинал: ~${ctx["min_qty"]*ctx["price"]:.2f}',
        f'VIP: {ctx["fee_level"]}  |  maker: {ctx["maker"]}  |  taker: {ctx["taker"]}',
        f'Безубыток: ${ctx["break_even"]}  |  мин. TP: ${ctx["min_tp"]}',
    ])
    return rows

def wizard(stdscr,env,existing_names=()):
    curses.curs_set(0)
    setup_colors()
    while True:
        try:
            catalog = available_usdt_swaps()
        except Exception as exc:
            retry = menu(stdscr, 'Limaffeine — список контрактов',
                ['Повторить запрос', 'Отмена'],
                ['Не удалось загрузить LIVE USDT linear SWAP из OKX.', str(exc)[:120]])
            if retry == 0:continue
            return None
        while True:
            coin = choose_ticker(stdscr, catalog)
            if coin is None:return None
            while True:
                try:ctx=load_contract(coin,env)
                except Exception as exc:
                    retry=menu(stdscr,f'Limaffeine — {coin}',
                        ['Повторить запрос','Изменить тикер','Отмена'],
                        ['Не удалось получить спецификацию, BID или VIP комиссии.',
                         str(exc)[:160]])
                    if retry==0:continue
                    if retry==2:return None
                    break
                # Require a fresh, explicit acknowledgement for PRE-MARKET.
                rule=contract_rule_type(ctx['spec'])
                if rule=='pre_market':
                    answer=confirm_pre_market(stdscr,coin)
                    if answer==2:return None
                    if answer!=0:break
                go=menu(stdscr, f'Limaffeine — {coin}',
                    ['Подтвердить и продолжить', 'Изменить тикер', 'Отмена'],
                    contract_preview(ctx))
                if go == 2:return None
                if go != 0:break
                steps=['step','grids','qty','tp','buys','real_tp','upper','name']
                while True:
                    j=0
                    while j>=0:
                        if j<len(steps):
                            key=steps[j]
                            # Back navigation and explicit edit both preserve typed values.
                            previous=ctx.get(key)
                            initial=(as_string(previous) if previous is not None and key!='name'
                                     else '')
                            if key=='name':
                                val=name_input(stdscr,f'Limaffeine — {coin}',existing_names,
                                               initial=ctx.get('name') or suggest_bot_name(coin,existing_names))
                            else:
                                val=numeric_input(stdscr,f'Limaffeine — {coin}',
                                                  lambda v,k=key:lines_for(k,ctx,v),
                                                  lambda s,k=key:validate_numeric(k,s,ctx),
                                                  initial=initial)
                            if val is None:
                                j-=1
                            else:
                                ctx[key]=val
                                j+=1
                            continue
                        # The chosen upper boundary can raise the minimum safe TP.
                        upper=ctx['upper']
                        worst=max(ctx['price'],upper)
                        req_tp=max(ctx['tick'],to_tick_up(
                            fee_break_even(worst,max(Decimal(0),ctx['maker']))
                            *Decimal('1.2'),ctx['tick']))
                        if ctx['tp']<req_tp:
                            screen(stdscr,f'Limaffeine — {coin}',[
                                f'TP ${ctx["tp"]} недостаточен для цены ${worst}.',
                                f'Минимум с запасом: ${req_tp}.',
                                'Нужно вернуться и увеличить TAKE PROFIT.'],
                                foot='Нажмите любую клавишу')
                            stdscr.get_wch()
                            ctx['min_tp']=req_tp
                            j=3
                            continue
                        break
                    if j<0:
                        break
                    confirm=menu(stdscr,'Limaffeine — СОЗДАНИЕ БОТА',
                        ['Создать бота','Изменить настройки','Отмена'],report(ctx))
                    if confirm==0:return ctx
                    if confirm==1:
                        # Keep the SAME contract/spec/BID and all chosen values.
                        continue
                    return None
                break
    return None



def persist(ctx,out,env_raw):
    verify_bundle(BASE)  # Standalone wizard cannot bypass the source pin.
    out=Path(out).expanduser().resolve()
    if out.exists() and any(out.iterdir()):
        raise RuntimeError(f'Каталог не пуст — ничего не перезаписываем: {out}')
    parent=out.parent
    if not parent.exists():raise RuntimeError(f'Нет родительского каталога: {parent}')
    out.mkdir(mode=0o700,exist_ok=True)
    (out/'state').mkdir(mode=0o700)
    (out/'logs').mkdir(mode=0o700)
    coin=ctx['coin']; ref=ctx['upper'] or ctx['price']
    cfg={'version':VER,'name':ctx.get('name',out.name),'instrument':ctx['instrument'], 'direction':'long',
        'td_mode':'cross','buy_type':'post_only','tp_type':'attached_limit',
        'grid_step':as_string(ctx['step']),'take_profit':as_string(ctx['tp']),
        'order_size':as_string(ctx['qty']/ctx['ct']),
        'buy_base_qty':as_string(ctx['qty']),
        'contract_value':as_string(ctx['ct']),
        'contract_lot':as_string(ctx['lot']),
        'contract_min':as_string(ctx['min_contracts']),
        'fee_group_id':str(ctx['spec'].get('groupId') or ''),
        'tick_size':as_string(ctx['tick']),
        'active_buy_orders':int(ctx.get('buys',25)),'active_tp_orders':int(ctx['real_tp']),
         'real_tp_target':int(ctx['real_tp']),
         'buy_buffer_orders':5,
         'buy_cancel_protect_steps':5,
         'tp_buffer_orders':int(ctx['buys'])+5,
        'max_grids':int(ctx['grids']),'max_exchange_orders':500,
        'upper_price':as_string(ctx['upper']),
        'capital_reference_price':as_string(ref),
        'price_at_setup':as_string(ctx['price']),
        'maker_fee_at_setup':as_string(ctx['maker']),
        'taker_fee_at_setup':as_string(ctx['taker']),
        'partial_buy_timeout_sec':5,
        'partial_buy_distance_steps':3,
        'partial_buy_policy_revision':2,
        'created_at':time.time(),'live_trading':False}
    cfg_path=out/'config.json'
    fd=os.open(cfg_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as f:json.dump(cfg,f,ensure_ascii=False,indent=2)
    shutil.copy2(BASE/'okx_bot.py',out/'okx_bot.py')
    shutil.copy2(BASE/'okx_terminal_accounting.py',out/'okx_terminal_accounting.py')
    shutil.copy2(BASE/'okx_latency.py',out/'okx_latency.py')
    shutil.copy2(BASE/'requirements.txt',out/'requirements.txt')
    return out


def main():
    parser=argparse.ArgumentParser(description='Create a NEW Limaffeine bot directory for OKX; no order writes.')
    parser.add_argument('--output',required=True,help='NEW empty bot directory, e.g. /var/lib/limaffeine/instances/btc01')
    from limaffeine_paths import ACCOUNT_ENV
    parser.add_argument('--env-file',default=str(ACCOUNT_ENV),help='Canonical account.env only')
    args=parser.parse_args()
    out=Path(args.output).expanduser().resolve()
    if out.exists() and any(out.iterdir()):
        parser.error(f'Output directory is NOT EMPTY: {out}')
    env,raw=read_env(args.env_file)
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error('Requires interactive SSH terminal (TTY)')
    result=curses.wrapper(lambda stdscr: wizard(stdscr,env))
    if result is None:
        print('Создание отменено. Торговых операций не было.')
        return
    saved=persist(result,out,raw)
    print('Конфигурация создана:',saved)
    print('Режим live_trading=false; ордера НЕ выставлялись.')
    print('Перед LIVE сначала read-only audit, отдельный systemd и проверка безопасности.')

if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:print('\nОтмена. Ордеров не было.',file=sys.stderr);sys.exit(130)
    except Exception as exc:print('STOP:',str(exc),file=sys.stderr);sys.exit(1)
