"""Presentation-only funding/PnL regression, exercising the actual renderer."""
import curses
import unittest
from unittest.mock import patch
import okx_setup as setup
import okxbot as manager

class Screen:
    def __init__(self,width=80,height=12,fail=False):
        self.width=width;self.height=height;self.fail=fail;self.text=[]
    def getmaxyx(self):return self.height,self.width
    def erase(self):self.text=[]
    def refresh(self):pass
    def addnstr(self,y,x,text,n,attr=0):
        if self.fail and text=='●':raise curses.error()
        assert 0<=y<self.height and x+setup.text_width(text[:n])<=self.width-1
        self.text.append((y,x,text[:n],attr))

class FundingColor(unittest.TestCase):
    attrs={name:i*256 for i,name in enumerate(('copper','light','muted','selected','tile','positive','negative','warning'),1)}
    def render(self,line,colors=True,width=80,fail=False,paint=True):
        scr=Screen(width,fail=fail)
        attrs=self.attrs if colors else {k:0 for k in self.attrs}
        with patch.object(setup,'_brand_attributes',return_value=attrs):
            manager._viewer_frame(scr,'Title',[line],0,'Back',paint_stats=paint)
        return scr
    def test_positive_negative_and_zero(self):
        for amount,role in [('+19.164214','positive'),('−4.556413','negative'),('-1.000001','negative'),('+0.000000','muted'),('−0.000000','muted')]:
            with self.subTest(amount=amount):
                line='FUNDING: '+amount+', 0ч 01м 02с назад';scr=self.render(line)
                self.assertIn((2,1,'FUNDING: ● '+line[9:],self.attrs['light']),scr.text)
                self.assertIn((2,10,'●',self.attrs[role]),scr.text)
    def test_no_colors_and_color_failure(self):
        for kw in ({'colors':False},{'fail':True}):
            scr=self.render('FUNDING: +1.000000, 1ч 00м 00с назад',**kw)
            self.assertTrue(any(t[2].startswith('FUNDING: ● +1.000000') for t in scr.text))
    def test_pnl_colors_and_unknown(self):
        for line,role in [('GRID PROFIT: +$1','positive'),('ИТОГОВЫЙ PnL: −$1','negative'),('Floating PnL: −$1','negative'),('Floating PnL: $0.00','light'),('Floating PnL: н/д','light')]:
            scr=self.render(line);value=line.split(':',1)[1]
            self.assertTrue(any(t[2]==value and t[3]==self.attrs[role] for t in scr.text))
    def test_funding_missing_data_is_warning(self):
        for line in ('FUNDING: +0.000000, ещё не обновлялся','FUNDING: +0.000000, нет данных','FUNDING: +1.000000, 1ч назад · ⚠ Funding: нет полной актуальной сверки >8ч','FUNDING: −1.000000, 1ч назад · неполная история'):
            scr=self.render(line);self.assertIn((2,10,'●',self.attrs['warning']),scr.text)
    def test_error_and_other_views(self):
        line='FUNDING: ошибка чтения';scr=self.render(line)
        self.assertTrue(any(t[2]==line for t in scr.text));self.assertFalse(any(t[2]=='●' for t in scr.text))
        line='FUNDING: +1.000000, 0ч 00м 00с назад';scr=self.render(line,paint=False)
        self.assertTrue(any(t[2]==line for t in scr.text));self.assertFalse(any(t[2]=='●' for t in scr.text))
    def test_narrow_terminal(self):
        scr=self.render('FUNDING: +1.000000, 0ч 00м 00с назад',width=24)
        self.assertTrue(any(t[2].startswith('FUNDING: ● +1.000000') for t in scr.text))
    def test_wide_stats_and_narrow_fallback_keep_values(self):
        lines=['GRID PROFIT: +$1','', 'ИТОГОВЫЙ PnL: +$2','', 'Прибыль за последние 24ч: +$1','Средний темп GRID:','⚠ Финансовая статистика устарела']
        for width in (80,120):
            scr=Screen(width,height=24)
            with patch.object(setup,'_brand_attributes',return_value=self.attrs):manager._viewer_frame(scr,'Title',lines,0,'Back',paint_stats=True)
            self.assertTrue(any(t[2].startswith('⚠') and t[3]==self.attrs['warning'] for t in scr.text))
            self.assertEqual(any(t[2]=='│' for t in scr.text),width>=106)
            self.assertTrue(any(t[2]=='ИТОГОВЫЙ PnL:' for t in scr.text))

if __name__=='__main__':unittest.main()
