# Optional browser walk-through (pip install playwright). Start the app first; it ADDS one demo ticket.
import sqlite3, datetime as dt
from playwright.sync_api import sync_playwright
B='http://127.0.0.1:5000'
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent; OUT=str(ROOT/'docs'/'screenshots')+'/'
errors=[]
with sync_playwright() as p:
    br=p.chromium.launch(); pg=br.new_page(viewport={'width':1366,'height':860}, device_scale_factor=2)
    pg.on('console', lambda m: m.type=='error' and errors.append(m.text)); pg.on('pageerror', lambda e: errors.append(str(e)))
    def shot(name, full=False): pg.screenshot(path=OUT+name+'.png', full_page=full)
    def go(u): pg.goto(B+u); pg.wait_for_load_state('networkidle')
    def login(u):
        go('/login'); pg.fill('[name=username]',u); pg.fill('[name=password]','Demo@12345'); pg.click('text=Sign in >> nth=-1'); pg.wait_for_load_state('networkidle')
    go('/login'); shot('01_login')
    login('supervisor'); pg.wait_for_timeout(500); shot('02_dashboard'); shot('03_dashboard_full',True)
    pg.select_option('#filters [name=state]','CA'); pg.wait_for_timeout(600); shot('04_dashboard_filtered')
    go('/customers/'); shot('05_customers')
    go('/customers/CUS-00001'); shot('06_customer_timeline')
    go('/tickets/'); shot('07_tickets')
    go('/scenarios'); shot('08_scenarios')
    c=sqlite3.connect(ROOT/'instance'/'crm.db')
    for i,(t,) in enumerate(c.execute('select ticket_id from support_tickets where scenario is not null order by scenario'),1):
        go('/tickets/'+t); shot(f'scenario_{i}')
    go('/followups?view=overdue'); shot('09_overdue_followups')
    go('/feedback?negative=1'); shot('10_negative_feedback')
    go('/reports?key=sla'); shot('11_report_sla')
    go('/reports?key=categories'); shot('12_report_categories')
    go('/admin/audit'); shot('13_audit_log')
    # UI workflow as an associate: ticket -> priority hint -> resolve -> feedback
    pg.click('text=Log out'); login('ashley')
    go('/tickets/new'); pg.fill('[name=customer_id]','CUS-00020'); pg.select_option('[name=category]','Billing Dispute')
    pg.fill('[name=subject]','Charged twice this month'); pg.fill('[name=description]','I was charged twice for November service.')
    pg.wait_for_timeout(900); print('HINT:', pg.inner_text('#suggest'))
    pg.check('[name=is_complaint]'); pg.fill('[name=desired_outcome]','Refund the duplicate charge'); shot('14_new_complaint')
    pg.click('text=Create ticket'); pg.wait_for_load_state('networkidle'); shot('15_ticket_created')
    url=pg.url.replace(B,''); tid=url.rsplit('/',1)[1]; print('CREATED',tid)
    pg.click('text=Log interaction'); pg.select_option('[name=direction]','Outbound'); pg.fill('[name=summary]','Confirmed the duplicate charge and told the customer we are reversing it.'); pg.click('text=Save interaction'); pg.wait_for_load_state('networkidle')
    pg.select_option('select[name=status]','Resolved'); pg.fill('textarea[name=notes]','Reversed the duplicate charge and emailed confirmation.'); pg.click('button:text-is("Update")'); pg.wait_for_load_state('networkidle')
    pg.click('text=Record feedback'); pg.select_option('[name=rating]','5'); pg.fill('[name=nps]','9'); pg.fill('[name=comments]','Sorted quickly, thank you.'); pg.click('text=Save feedback'); pg.wait_for_load_state('networkidle'); shot('16_ticket_resolved',True)
    go('/'); pg.wait_for_timeout(500); shot('17_associate_dashboard')
    m=br.new_page(viewport={'width':390,'height':844}); m.goto(B+'/login'); m.fill('[name=username]','ashley'); m.fill('[name=password]','Demo@12345'); m.click('button:text-is("Sign in")'); m.wait_for_load_state('networkidle'); m.wait_for_timeout(500)
    print('mobile overflow px', m.evaluate('document.documentElement.scrollWidth-innerWidth'))
    m.screenshot(path=OUT+'18_mobile.png')
    br.close()
print('console errors:', errors)
