"""Hypothetical portfolio tracker. Inception 1 Jan 2027, built forward only.
US: $10,000 lump / $1,000/mo SIP x10. India: Rs 1,00,000 lump / Rs 10,000/mo SIP x10.
Prices: Yahoo adjusted closes from inception (31 Dec 2026 close = inception price).
LIQUIDBEES price is flat by design (returns paid as units), so Indian cash is
modelled accruing at 5.5%/yr. Simulated 2x Nifty = 2x daily Nifty return
minus 1%/yr financing/expense drag (front-month futures proxy)."""
import requests, pandas as pd, numpy as np, json, datetime
INCEPTION='2026-12-31'
def get(sym):
    url=f'https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1y&interval=1d&events=div,splits'
    r=requests.get(url,headers={'User-Agent':'Mozilla/5.0'},timeout=30); r.raise_for_status()
    res=r.json()['chart']['result'][0]
    return pd.DataFrame({'t':pd.to_datetime(res['timestamp'],unit='s',utc=True).tz_convert('America/New_York').tz_localize(None).normalize(),
                         sym:res['indicators']['adjclose'][0]['adjclose']}).dropna()
US_T=['QLD','TQQQ','QQQ','SGOV','VTI','TLT','IEF','GLD','DBC','SHY','^GSPC','^NDX']
IN_T=['NIFTYBEES.NS','GOLDBEES.NS','LTGILTBEES.NS','^NSEI']
df=None
for s in US_T+IN_T:
    d=get(s); df=d if df is None else df.merge(d,on='t',how='outer')
df=df.sort_values('t').ffill()
df=df[df.t>=INCEPTION].reset_index(drop=True)
# synthetic series
days=(df.t-df.t.iloc[0]).dt.days
df['LIQUID']=1000*(1.055)**(days/365.25)
r=df['^NSEI'].pct_change().fillna(0)
df['NIFTY2X']=100*np.cumprod(1+2*r-0.01/252)
dates=df.t.dt.strftime('%Y-%m-%d').tolist()

def metrics(vals,capital):
    vals=np.array(vals,float)
    out={'final':round(vals[-1]),'returnPct':round((vals[-1]/capital-1)*100,2) if capital else None,
         'maxDD':round((vals/np.maximum.accumulate(vals)-1).min()*100,1) if len(vals)>1 else 0}
    if len(vals)>20:
        rets=pd.Series(vals).pct_change().dropna(); yrs=(df.t.iloc[-1]-df.t.iloc[0]).days/365.25
        out['cagr']=round(((vals[-1]/capital)**(1/yrs)-1)*100,1) if yrs>0.25 else None
        out['vol']=round(rets.std()*np.sqrt(252)*100,1)
        downside=rets[rets<0].std()
        out['sharpe']=round(rets.mean()/rets.std()*np.sqrt(252),2) if rets.std()>0 else None
        out['sortino']=round(rets.mean()/downside*np.sqrt(252),2) if downside and downside>0 else None
    return out
def buy_hold(sym,cap): return (cap*df[sym]/df[sym].iloc[0]).tolist()
def sig(sym,res,g,cap):
    sub=df.copy(); sub['q']=sub.t.dt.to_period('Q')
    qends=set(sub.groupby('q').tail(1).index.tolist()); hist=[]
    sh=.6*cap/sub[sym].iloc[0]; ssh=.4*cap/sub[res].iloc[0]
    target=.6*cap*(1+g); skip=0; prev=sub[sym].iloc[0]; vals=[]
    for i,row in sub.iterrows():
        vals.append(sh*row[sym]+ssh*row[res])
        if i in qends and i!=sub.index[-1] and i!=0:
            stock,resv=sh*row[sym],ssh*row[res]
            if row[sym]/prev-1>=1:
                tot=stock+resv; sh=.6*tot/row[sym]; ssh=.4*tot/row[res]
            else:
                if hist and row[sym]<=.7*max(hist[-8:]) and skip==0: skip=1
                if stock>target and skip>0: skip-=1
                elif stock>target: ssh+=(stock-target)/row[res]; sh=target/row[sym]
                else:
                    buy=min(target-stock,.9*resv); sh+=buy/row[sym]; ssh-=buy/row[res]
            target=sh*row[sym]*(1+g); hist.append(row[sym]); prev=row[sym]
    stock=sh*sub[sym].iloc[-1]; resv=ssh*sub[res].iloc[-1]
    nxt=(sub.t.iloc[-1]+pd.offsets.QuarterEnd(1)).strftime('%d %b %Y')
    cur='$' if cap==10000 else 'Rs '
    signal=(f"Next checkpoint {nxt}: sleeve {cur}{stock:,.0f} vs target {cur}{target:,.0f} "
            f"({'sell' if stock>target else 'buy'} territory); reservoir {resv/(stock+resv)*100:.0f}%. No action until checkpoint.")
    return vals,signal
def sip(sym,monthly,n,cap_total):
    sub=df.copy(); sub['m']=sub.t.dt.to_period('M')
    firsts=[i for i in sub.groupby('m').head(1).index.tolist() if i>0][:n]
    # first instalment at inception
    sh=monthly/sub[sym].iloc[0]; contrib=monthly; vals=[]; done=1
    for i,row in sub.iterrows():
        if i in firsts and done<n:
            sh+=monthly/row[sym]; contrib+=monthly; done+=1
        vals.append(sh*row[sym])
    signal=(f"Instalment {done} of {n} invested; {n-done} remaining, then track only." if done<n
            else "All 10 instalments invested. Track only.")
    return vals,contrib,signal
def allocation(weights,cap):
    sub=df.copy(); sub['p']=sub.t.dt.to_period('Y')
    ends=set(sub.groupby('p').tail(1).index.tolist())
    sh={s:w*cap/sub[s].iloc[0] for s,w in weights.items()}; vals=[]
    for i,row in sub.iterrows():
        v=sum(sh[s]*row[s] for s in weights); vals.append(v)
        if i in ends and i!=sub.index[-1] and i!=0:
            sh={s:w*v/row[s] for s,w in weights.items()}
    v=vals[-1]
    drift=', '.join(f"{s.replace('.NS','')} {sh[s]*sub[s].iloc[-1]/v*100:.0f}%/{w*100:.0f}%" for s,w in weights.items())
    return vals,f"Annual rebalance only. Weights now/target: {drift}."

# ---- P/E series for dynamic SIP + indicators ----
def fetch_pe():
    out={}
    try:
        d=requests.get('https://historyofmarket.com/api/ndx/forward-pe.json',headers={'User-Agent':'Mozilla/5.0'},timeout=30).json()
        f=pd.DataFrame(d['forward']+d['forwardOwn']); f['t']=pd.to_datetime(f.date)
        f=f.drop_duplicates('t').sort_values('t')
        s=f[f.t>f.t.max()-pd.DateOffset(years=20)].value
        out['NDX']={'dates':f.t.dt.strftime('%Y-%m-%d').tolist(),'values':[round(float(x),2) for x in f.value],
                    'mean':round(float(s.mean()),2),'sd':round(float(s.std()),2),'current':d['current']['forwardOwn']}
    except Exception as e: print('NDX PE failed',e)
    try:
        import io
        r=requests.get('https://downstox.com/api/index-pe/nifty-50/download',headers={'User-Agent':'Mozilla/5.0'},timeout=30)
        lines=[l for l in r.text.splitlines() if not l.startswith('#')]
        nf=pd.read_csv(io.StringIO('\n'.join(lines))); nf['t']=pd.to_datetime(nf.Month)+pd.offsets.MonthEnd(0)
        s=nf[nf.t>nf.t.max()-pd.DateOffset(years=20)].PE
        out['NIFTY']={'dates':nf.t.dt.strftime('%Y-%m-%d').tolist(),'values':[round(float(x),2) for x in nf.PE],
                      'mean':round(float(s.mean()),2),'sd':round(float(s.std()),2),'current':float(nf.PE.iloc[-1])}
    except Exception as e: print('Nifty PE failed',e)
    return out
PE=fetch_pe()
def pe_at(key,date):
    p=PE[key]; v=p['values'][0]
    for d,val in zip(p['dates'],p['values']):
        if d<=str(date)[:10]: v=val
        else: break
    return v
def sip_multiplier(pe,mean,sd):
    z=(pe-mean)/sd
    if z<-2: return 1.5
    if z<=-2: return 1.4
    if z<=-1.5: return 1.3
    if z<=-1: return 1.2
    if z<=-0.5: return 1.1
    if z>2: return 0.0
    if z>=2: return 0.6
    if z>=1.5: return 0.7
    if z>=1: return 0.8
    if z>=0.5: return 0.9
    return 1.0
def dynamic_sip(sym,cash_sym,monthly,n,cap,pe_key):
    """Fixed total budget: instalment scaled by P/E z-score; residual cash earns cash-fund return."""
    sub=df.copy(); sub['m']=sub.t.dt.to_period('M')
    firsts=[i for i in sub.groupby('m').head(1).index.tolist() if i>0]
    cash=cap; sh=0; done=0; vals=[]; last_mult=None
    for i,row in sub.iterrows():
        if (i==0 or i in firsts) and done<n:
            pe=pe_at(pe_key,row.t); last_mult=sip_multiplier(pe,PE[pe_key]['mean'],PE[pe_key]['sd'])
            amt=min(monthly*last_mult,cash); sh+=amt/row[sym]; cash-=amt; done+=1
        # cash accrues with cash fund
        if i>0: cash*=row[cash_sym]/sub[cash_sym].iloc[i-1]
        vals.append(sh*row[sym]+cash)
    cur='$' if cap==10000 else 'Rs '
    signal=(f"Instalment {done} of {n}; latest P/E multiplier {last_mult:.1f}x base. "
            f"Residual cash {cur}{cash:,.0f} in {'SGOV' if cash_sym=='SGOV' else 'LIQUIDBEES'}." if done<n
            else f"All {n} instalments done; residual cash {cur}{cash:,.0f}. Track only.")
    return vals,cap,signal

P=[]
def add(name,cur,desc,rationale,vals,signal,capital,contrib=None):
    P.append({'name':name,'currency':cur,'description':desc,'rationale':rationale,
              'metrics':metrics(vals,contrib or capital),'signal':signal,
              'contributed':contrib or capital,'values':[round(v) for v in vals]})
    print(name,P[-1]['metrics'])
U,I=10000,100000
add('QLD buy & hold','USD','$10,000 in QLD (2x Nasdaq-100 daily)','Maximum Nasdaq beta at 2x daily leverage; the benchmark managed variants must justify themselves against. Drawdowns of -60%+ are the price.',buy_hold('QLD',U),'Untouched. Track value only.',U)
v,s=sig('QLD','SGOV',.06,U); add('QLD 6Sig','USD','60% QLD / 40% SGOV, +6%/quarter target, 30-Down, 100-Up','Value averaging: a target line rising 6%/quarter forces buying after falls and trimming after rises; SGOV reservoir is crash ammunition. Lags plain QLD in smooth bull markets.',v,s,U)
v,s=sig('TQQQ','SGOV',.09,U); add('TQQQ 9Sig','USD','60% TQQQ / 40% SGOV, +9%/quarter target','Same logic at 3x leverage. Monetises sharp V-crashes hardest; a grinding bear drains the reservoir and leaves it near 100% in a 3x fund.',v,s,U)
v,c,s=sip('TQQQ',1000,10,U); add('TQQQ SIP','USD','$1,000/month x 10 into TQQQ, then hold','Dollar-cost averaging into 3x leverage smooths entry timing with no sell discipline. Total invested equals the $10,000 lump sums.',v,s,U,c)
v,c,s=sip('QLD',1000,10,U); add('QLD SIP','USD','$1,000/month x 10 into QLD, then hold','Entry-smoothing into 2x leverage at roughly half the TQQQ drawdown.',v,s,U,c)
v,c,s=dynamic_sip('QQQ','SGOV',1000,10,U,'NDX'); add('QQQ Dynamic SIP (P/E)','USD','$1,000/month x 10 into QQQ, scaled by Nasdaq-100 forward P/E z-score vs 20y mean/SD; residual in SGOV','Buy more when valuation is below its long-run average, less (or nothing beyond +2 SD) when expensive: -0.5 SD +10%, -1 SD +20%, -1.5 SD +30%, -2 SD +40%, beyond -2 SD +50%; mirrored decreases above average, stop beyond +2 SD. Fixed $10,000 budget, unspent cash stays in SGOV.',v,s,U,c)
add('QQQ buy & hold','USD','$10,000 in QQQ','Unleveraged Nasdaq-100 reference; extra leveraged return must compensate for extra drawdown.',buy_hold('QQQ',U),'Untouched reference.',U)
v,s=allocation({'VTI':.30,'TLT':.40,'IEF':.15,'GLD':.075,'DBC':.075},U)
add('S&P 500 index','USD','$10,000 in S&P 500 index (price return)','Broad US market benchmark, shown dashed. Price return only, no dividends, so it slightly understates a fund.',buy_hold('^GSPC',U),'Benchmark. Track only.',U)
add('Nasdaq-100 index','USD','$10,000 in Nasdaq-100 index (price return)','The underlying index for QQQ/QLD/TQQQ, shown dashed. Price return only.',buy_hold('^NDX',U),'Benchmark. Track only.',U)
add('All Weather (Dalio)','USD','30% VTI, 40% TLT, 15% IEF, 7.5% GLD, 7.5% DBC; annual rebalance','Risk parity: an asset for each regime - growth, deflation, inflation - so no single regime ruins the portfolio. Low bull-market return is by design.',v,s,U)
v,s=allocation({'QLD':.30,'TLT':.40,'IEF':.15,'GLD':.075,'DBC':.075},U)
add('All Weather, QLD sleeve','USD','All Weather with 30% QLD instead of VTI','Levers the equity sleeve 2x to raise its risk contribution toward parity with bonds, weights unchanged.',v,s,U)
v,s=allocation({'VTI':.40,'TLT':.20,'SHY':.20,'GLD':.20},U)
add('Golden Butterfly','USD','40% VTI, 20% TLT, 20% SHY, 20% GLD (simplified)','Five-sleeve smoother ride than 60/40; simplified here without small-cap value.',v,s,U)
v,s=allocation({'VTI':.25,'TLT':.25,'GLD':.25,'SHY':.25},U)
add('Permanent Portfolio','USD','25% each VTI, TLT, GLD, SHY','Harry Browne: one asset each for prosperity, deflation, inflation, recession. Capital preservation over growth.',v,s,U)
v,s=allocation({'VTI':.60,'IEF':.40},U)
add('60/40','USD','60% VTI / 40% IEF; annual rebalance','Classic balanced benchmark; anything fancier must beat it risk-adjusted.',v,s,U)
# India
add('NiftyBeES buy & hold','INR','Rs 1,00,000 in NiftyBeES','Plain Nifty 50 exposure; the Indian reference portfolio.',buy_hold('NIFTYBEES.NS',I),'Untouched. Track value only.',I)
v,c,s=sip('NIFTYBEES.NS',10000,10,I); add('NiftyBeES SIP','INR','Rs 10,000/month x 10 into NiftyBeES, then hold','Entry-smoothing into the Nifty; total invested equals the Rs 1,00,000 lump sums.',v,s,I,c)
v,c,s=dynamic_sip('NIFTYBEES.NS','LIQUID',10000,10,I,'NIFTY'); add('NiftyBeES Dynamic SIP (P/E)','INR','Rs 10,000/month x 10 into NiftyBeES, scaled by Nifty trailing P/E z-score vs 20y mean/SD; residual in LIQUIDBEES','Same valuation-scaled SIP rule as QQQ Dynamic SIP, using Nifty 50 trailing P/E (Downstox/NSE monthly) against its 20-year mean and SD. Fixed Rs 1,00,000 budget.',v,s,I,c)
add('Nifty 2x (simulated futures)','INR','Rs 1,00,000 in simulated 2x front-month Nifty futures','QLD analogue for India: 2x daily Nifty return minus 1%/yr financing drag. No leveraged ETF exists in India, so this is a futures simulation, not a fund.',buy_hold('NIFTY2X',I),'Untouched. Simulated; track value only.',I)
v,s=sig('NIFTY2X','LIQUID',.04,I); add('Nifty 2x Sig','INR','60% simulated 2x Nifty / 40% LIQUIDBEES, +4%/quarter target','6Sig logic adapted to Nifty: lower 4%/quarter target because Nifty is calmer than Nasdaq; LIQUIDBEES reservoir modelled at 5.5%/yr.',v,s,I)
add('Nifty 50 index','INR','Rs 1,00,000 in Nifty 50 index (price return)','Indian benchmark, shown dashed. Price return only; NiftyBeES includes reinvested dividends net of fees, so small gaps are expected.',buy_hold('^NSEI',I),'Benchmark. Track only.',I)
v,s=allocation({'NIFTYBEES.NS':.30,'LTGILTBEES.NS':.40,'LIQUID':.15,'GOLDBEES.NS':.15},I)
add('India All Weather','INR','30% NiftyBeES, 40% LTGILTBEES, 15% LIQUIDBEES, 15% GOLDBEES; annual rebalance','Dalio regimes with Indian instruments; gold takes both inflation sleeves since no broad commodity ETF is used.',v,s,I)
v,s=allocation({'NIFTYBEES.NS':.60,'LTGILTBEES.NS':.40},I)
add('India 60/40','INR','60% NiftyBeES / 40% LTGILTBEES; annual rebalance','Indian balanced benchmark.',v,s,I)
v,s=allocation({'NIFTYBEES.NS':.25,'LTGILTBEES.NS':.25,'GOLDBEES.NS':.25,'LIQUID':.25},I)
add('India Permanent Portfolio','INR','25% each NiftyBeES, LTGILTBEES, GOLDBEES, LIQUIDBEES','Browne regimes with Indian instruments.',v,s,I)
v,c,s=sip('NIFTY2X',10000,10,I); add('Nifty 2x SIP','INR','Rs 10,000/month x 10 into simulated 2x Nifty, then hold','Entry-smoothing into simulated 2x Nifty futures exposure.',v,s,I,c)



# indicators (full history, not just since inception)
def last(sym):
    try: return get(sym)[sym].dropna()
    except Exception: return None
def pct(s,n):
    if s is None or len(s)<20: return None
    n=min(n,len(s)-1); return round((s.iloc[-1]/s.iloc[-1-n]-1)*100,1)
ind={}
for label,sym,unit,note in [
 ('US 10Y yield','%5ETNX','%','Long rate: drives TLT and growth-stock discount rates'),
 ('US 3M T-bill yield','%5EIRX','%','SGOV reservoir return proxy'),
 ('VIX','%5EVIX','','S&P 500 implied volatility'),
 ('VXN','%5EVXN','','Nasdaq-100 implied volatility; options premium gauge'),
 ('Dollar index (DXY)','DX-Y.NYB','','Strong dollar = headwind for multinationals/commodities'),
 ('USD/INR','USDINR=X','','Rupee cost of dollar assets; LRS/TCS calculations'),
 ('TLT price','TLT','$','Long-bond sleeve health check'),
 ('India VIX','%5EINDIAVIX','','Nifty implied volatility')]:
    s=last(sym)
    if s is not None:
        ind[label]={'value':round(float(s.iloc[-1]),2),'unit':unit,'note':note}
        if label in ('Dollar index (DXY)','USD/INR','TLT price'): ind[label]['change1y']=pct(s,252)
tnx,irx=last('%5ETNX'),last('%5EIRX')
if tnx is not None and irx is not None:
    ind['10Y-3M spread']={'value':round(float(tnx.iloc[-1]-irx.iloc[-1]),2),'unit':'pp','note':'Negative = inverted curve'}
qqq=last('QQQ')
if qqq is not None:
    ind['QQQ vs 200-day avg']={'value':round((qqq.iloc[-1]/qqq.tail(200).mean()-1)*100,1),'unit':'%','note':'Trend regime'}
nsei=last('%5ENSEI')
if nsei is not None:
    ind['Nifty 50']={'value':round(float(nsei.iloc[-1])),'unit':'','change1y':pct(nsei,252),
                     'note':f"{(nsei.iloc[-1]/nsei.tail(200).mean()-1)*100:+.1f}% vs 200-day average"}
try:
    d=requests.get('https://historyofmarket.com/api/ndx/forward-pe.json',headers={'User-Agent':'Mozilla/5.0'},timeout=30).json()
    ind['Nasdaq-100 forward P/E']={'value':d['current']['forwardOwn'],'unit':'x','note':'20y mean 19.9x, +/-1 SD = 15.5x / 24.4x'}
    ind['Nasdaq-100 trailing P/E']={'value':d['current']['trailing'],'unit':'x','note':'Cap-weighted trailing multiple'}
except Exception as e: print('PE fetch failed',e)
if 'NIFTY' in PE:
    p=PE['NIFTY']; z=(p['current']-p['mean'])/p['sd']
    ind['Nifty 50 P/E']={'value':p['current'],'unit':'x','note':f"20y mean {p['mean']}x, SD {p['sd']}x; now {z:+.2f} SD. Dynamic SIP multiplier {sip_multiplier(p['current'],p['mean'],p['sd']):.1f}x. Source: Downstox/NSE"}
if 'NDX' in PE:
    p=PE['NDX']; z=(p['current']-p['mean'])/p['sd']
    ind['Nasdaq-100 forward P/E']['note']=f"20y mean {p['mean']}x, SD {p['sd']}x; now {z:+.2f} SD. Dynamic SIP multiplier {sip_multiplier(p['current'],p['mean'],p['sd']):.1f}x"
try:
    import io
    r=requests.get('https://fred.stlouisfed.org/graph/fredgraph.csv?id=IRLTLT01INM156N',headers={'User-Agent':'Mozilla/5.0'},timeout=15)
    s=pd.read_csv(io.StringIO(r.text)).dropna()
    ind['India 10Y yield']={'value':round(float(s.iloc[-1,1]),2),'unit':'%','note':'Monthly, FRED/OECD'}
except Exception as e: print('India 10Y failed',e)

# ---- long-only investor sentiment per indicator: green = favourable, red = unfavourable ----
def _sent(key):
    v=ind[key]['value']
    if 'P/E' in key:
        mean=24.5 if 'trailing' in key else PE['NDX' if 'Nasdaq' in key else 'NIFTY']['mean']
        return 'positive' if v<mean else 'negative'  # cheap vs history favours buyer
    if key=='VIX': return 'negative' if v>19.5 else 'positive'      # above long-run avg fear
    if key=='VXN': return 'negative' if v>24 else 'positive'
    if key=='India VIX': return 'negative' if v>15 else 'positive'
    if key=='US 10Y yield': return 'negative' if v>4.5 else 'positive'  # high discount rate hurts equities/bonds
    if key=='India 10Y yield': return 'negative' if v>7.5 else 'positive'
    if key=='US 3M T-bill yield': return 'positive' if v>3 else 'neutral'  # reservoir earns well
    if key=='10Y-3M spread': return 'positive' if v>0 else 'negative'    # inverted = recession signal
    if key=='TLT price': return 'positive' if (ind[key].get('change1y') or 0)>0 else 'negative'
    if key=='Dollar index (DXY)': return 'negative' if (ind[key].get('change1y') or 0)>0 else 'positive'
    if key=='USD/INR': return 'negative' if (ind[key].get('change1y') or 0)>0 else 'positive'  # rupee weakening
    if key=='QQQ vs 200-day avg': return 'positive' if v>0 else 'negative'
    if key=='Nifty 50': return 'positive' if 'vs 200-day' in ind[key]['note'] and not ind[key]['note'].startswith('-') else 'negative'
    return 'neutral'
for _k in ind: ind[_k]['sentiment']=_sent(_k)

out={'inception':'2027-01-01','generated':datetime.datetime.now(datetime.timezone.utc).isoformat(),
     'dates':dates,'portfolios':P,'indicators':ind,
     'notes':'Hypothetical, built forward from 1 Jan 2027 (31 Dec 2026 closes). Adjusted prices, no taxes/costs. SIPs: 10 monthly instalments then hold. LIQUIDBEES modelled at 5.5%/yr (price is flat by design). Simulated 2x Nifty = 2x daily Nifty return minus 1%/yr drag.'}
json.dump(out,open('data.json','w'))
print('written',dates)

# ---- simulator data: daily adjusted prices from Jan 2021 for browser-side backtests ----
sim=None
for s in US_T+IN_T:
    url=f'https://query1.finance.yahoo.com/v8/finance/chart/{s}?range=10y&interval=1d&events=div,splits'
    r=requests.get(url,headers={'User-Agent':'Mozilla/5.0'},timeout=30); r.raise_for_status()
    res=r.json()['chart']['result'][0]
    d=pd.DataFrame({'t':pd.to_datetime(res['timestamp'],unit='s',utc=True).tz_convert('America/New_York').tz_localize(None).normalize(),
                    s:res['indicators']['adjclose'][0]['adjclose']}).dropna()
    sim=d if sim is None else sim.merge(d,on='t',how='outer')
sim=sim.sort_values('t').ffill()
sim=sim[sim.t>='2020-12-31'].reset_index(drop=True)
sdays=(sim.t-sim.t.iloc[0]).dt.days
sim['LIQUID']=1000*(1.055)**(sdays/365.25)
sr=sim['^NSEI'].pct_change().fillna(0)
sim['NIFTY2X']=100*np.cumprod(1+2*sr-0.01/252)
sim_out={'pe':PE,'dates':sim.t.dt.strftime('%Y-%m-%d').tolist(),
         'prices':{c:[round(float(x),4) for x in sim[c]] for c in sim.columns if c!='t'}}
json.dump(sim_out,open('sim-data.json','w'))
print('sim-data',len(sim_out['dates']),sim_out['dates'][0],sim_out['dates'][-1])
