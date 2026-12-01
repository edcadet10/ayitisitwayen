"""Generate native bilingual candidate pages from reviewed, versioned public data."""
import argparse
from collections import Counter
from datetime import date
import hashlib
from html import escape as esc
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import quote, urlparse
from xml.sax.saxutils import escape as xml_escape

ROOT = Path(__file__).resolve().parents[1]
SITE = 'https://www.ayitisitwayen.org'
COPY = json.loads((ROOT / 'data/candidate-copy.json').read_text(encoding='utf-8'))
SEO = json.loads((ROOT / 'data/site-seo.json').read_text(encoding='utf-8'))
CANDIDATE_REVISION = SEO.get('candidate_revision', SEO['content_revision'])
EDITORIAL = json.loads((ROOT / 'data/candidate-editorial.json').read_text(encoding='utf-8'))
OFFICES = {'Président': 'president', 'Sénateur': 'senator', 'Député': 'deputy', 'Maire': 'mayor', 'CASEC': 'casec', 'ASEC': 'asec'}
CATEGORIES = [('articles','▤'),('videos','▷'),('interviews','◉'),('campaign','◈'),('public_records','▥'),('social','@'),('positions','◇'),('history','⌁')]
PAGE_SIZE = 24
PORTRAIT_SIZES = '(max-width:360px) calc((100vw - 40px)/2), (max-width:650px) calc((100vw - 55px)/2), (max-width:1000px) calc((100vw - 90px)/3), (max-width:1200px) calc((100vw - 115px)/4), 272px'

def t(key, lang): return COPY[key][lang]
def seo(key,lang,**values):return SEO['copy'][key][lang].format(**values)
def modified(registry,sources=()):return max([CANDIDATE_REVISION,registry['reviewed_at']]+[source['reviewed_at'] for source in sources])
def profile_modified(registry,person,sources):
    dates=[article['updated_at'] for article in EDITORIAL['articles'] if article['status']=='published' and person['id'] in article['candidate_ids']]
    return max([modified(registry,sources)]+dates)
def sitemap(entries):
    return '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+''.join(f'<url><loc>{xml_escape(SITE+path)}</loc><lastmod>{date}</lastmod></url>' for path,date in entries)+'</urlset>\n'
def breadcrumbs(lang,items):
    return {'@type':'BreadcrumbList','itemListElement':[{'@type':'ListItem','position':index,'name':name,'item':SITE+path} for index,(name,path) in enumerate([(t('elections',lang),prefix(lang))]+items,1)]}
def normalize(value): return ''.join(c for c in unicodedata.normalize('NFD', value.casefold()) if not unicodedata.combining(c))
def compact(value): return json.dumps(value, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
def prefix(lang): return '/en/' if lang == 'en' else '/'
def directory(lang): return prefix(lang) + 'candidates/'
def profile_url(person, lang): return directory(lang) + person['id'] + '/'
def label(key, lang): return esc(t(key, lang))
def safe_url(value):
    parsed = urlparse(value)
    assert parsed.scheme == 'https' and parsed.hostname and not parsed.username and not parsed.password
    return value

def load():
    registry = json.loads((ROOT / 'data/candidates/registry.json').read_text(encoding='utf-8'))
    enrichment = json.loads((ROOT / 'data/candidates/enrichment.json').read_text(encoding='utf-8'))
    published = json.loads((ROOT / 'data/candidates/ale-vote-portraits.json').read_text(encoding='utf-8'))
    for person in registry['candidates'] + registry.get('retained_candidates', []):
        record = published['profiles'].get(person['id'])
        if not record:
            continue
        assert person['office'] == 'president' and record['name'] == person['name']
        asset = '/assets/candidates/ale-vote/' + person['id'] + '.jpg'
        assert hashlib.sha256((ROOT / asset.lstrip('/')).read_bytes()).hexdigest() == record['sha256']
        assert safe_url(record['source']).startswith('https://alevote.com/#k-')
        entry = enrichment['profiles'].setdefault(person['id'], {'source_ids': []})
        entry['ale_vote'] = {'path': asset, 'source': record['source']}
        if 'reference_photo' in record:
            reference = record['reference_photo']
            safe_url(reference['url'])
            if 'license_url' in reference:
                safe_url(reference['license_url'])
            entry['ale_vote']['reference_photo'] = reference
    history = json.loads((ROOT / 'data/candidates/history-index.json').read_text(encoding='utf-8'))
    for source_id, source in history['publications'].items():
        assert source_id not in enrichment['publications']
        enrichment['publications'][source_id]=source
    for person_id, entry in history['profiles'].items():
        current=enrichment['profiles'].setdefault(person_id,{'source_ids':[]})
        current['source_ids']=list(dict.fromkeys(current.get('source_ids',[])+entry['source_ids']))
        current.setdefault('source_relations',{}).update(entry.get('source_relations',{}))
    social = json.loads((ROOT / 'data/candidates/reviewed-social.json').read_text(encoding='utf-8'))
    assert social['status'] == 'reviewed'
    # Original pieces follow their explicit publication status. The initial
    # reviewed import also contains article pointers; regenerate those below
    # so later corrections or a return to draft cannot leave a stale web node.
    imported_articles={source_id for source_id,source in social['publications'].items()
                       if source_id.startswith('ayiti-analysis-') and source['url'].startswith(SITE+'/elections/analysis/')}
    for source_id, source in social['publications'].items():
        if source_id in imported_articles:continue
        assert source_id not in enrichment['publications']
        enrichment['publications'][source_id] = source
    for person_id, entry in social['profiles'].items():
        current = enrichment['profiles'].setdefault(person_id, {'source_ids': []})
        current['source_ids'] = list(dict.fromkeys(current.get('source_ids', []) + [sid for sid in entry['source_ids'] if sid not in imported_articles]))
        current.setdefault('source_relations', {}).update({sid:relation for sid,relation in entry['source_relations'].items() if sid not in imported_articles})
    for article in EDITORIAL['articles']:
        if article['status']!='published':continue
        source_id='ayiti-analysis-'+hashlib.sha256(article['slug'].encode()).hexdigest()[:24]
        enrichment['publications'][source_id]={
            'id':source_id,'url':SITE+'/elections/analysis/'+article['slug']+'/',
            'publisher':'Ayiti Sitwayen','type':'opinion' if article['kind']=='opinion' else 'journalism',
            'categories':['articles','positions'],'format':'article','title':article['title'],
            'summary':article['description'],'published_at':article['published_at'],
            'reviewed_at':article['updated_at'],'review_status':'reviewed','editorial_level':'summary'}
        for person_id in article['candidate_ids']:
            current=enrichment['profiles'].setdefault(person_id,{'source_ids':[]})
            if source_id not in current['source_ids']:current['source_ids'].append(source_id)
            current.setdefault('source_relations',{})[source_id]='headline'
    assert registry['status'] == 'reviewed' and registry['total'] == len(registry['candidates'])
    people = registry['candidates']; retained = registry.get('retained_candidates', []); ids = set()
    for person in people + retained:
        if person in retained:
            assert person['last_observed_at'] < person['not_observed_at'] <= registry['reviewed_at']
        assert re.fullmatch('[a-z0-9-]{10,45}', person['id']) and person['id'] not in ids
        assert person['office'] in OFFICES.values() and person['status'] in ['preliminary','validated','withdrawn','rejected']
        ids.add(person['id'])
    assert Counter(p['office'] for p in people) == Counter(registry['office_counts'])
    for person_id, entry in enrichment['profiles'].items():
        assert person_id in ids
        entry['sources']=[enrichment['publications'][source_id] for source_id in entry.get('source_ids',[])]
        if entry.get('portrait'):
            p=entry['portrait']; assert p['path'].startswith('/assets/candidates/') and (ROOT / p['path'].lstrip('/')).resolve().is_relative_to(ROOT) and (ROOT / p['path'].lstrip('/')).is_file();safe_url(p['source_url'])
            assert re.fullmatch(r'\d{1,3}% \d{1,3}%',p.get('position','50% 30%'))
            for variant in p['variants']:
                asset=variant['path'];assert re.fullmatch(r'/assets/candidates/[a-z0-9-]+\.(?:webp|jpg)',asset) and (ROOT/asset.lstrip('/')).is_file()
                if asset.endswith('.jpg'):
                    assert p.get('unmodified_original') and len(p['variants'])==1 and p['path']==asset==p['web_path']
                    assert 0<variant['width']<=10000 and 0<variant['height']<=10000
                    assert (ROOT/asset.lstrip('/')).read_bytes().startswith(b'\xff\xd8\xff')
                else:
                    assert variant['width'] in [160,320,480] and variant['height']*4==variant['width']*5
            assert re.fullmatch(r'/assets/candidates/[a-z0-9-]+\.(?:webp|jpg)',p['web_path']) and (ROOT/p['web_path'].lstrip('/')).is_file()
        aliases=entry.get('name_variants',[])
        for website in entry.get('websites',[]):
            safe_url(website['url'])
            assert website['kind'] in ('campaign_website','party_website','movement_website','personal_website')
            assert website['source_id'] in entry.get('source_ids',[])
            date.fromisoformat(website['checked_at'])
            if website.get('note_key'):assert website['note_key'] in COPY
        assert len({alias['name'].casefold() for alias in aliases})==len(aliases)
        for alias in aliases:
            assert isinstance(alias['name'],str) and 3<=len(alias['name'])<=160 and alias['source_id'] in entry.get('source_ids',[])
        seen=set()
        for source in entry.get('sources',[]):
            assert re.fullmatch('[a-z0-9-]{3,80}',source['id']) and source['id'] not in seen and source['review_status'] in ['reviewed','indexed']
            seen.add(source['id']);safe_url(source['url'])
            assert source['type'] in ['journalism','official','campaign_source','social_source','opinion','archive_source']
            assert all(category in dict(CATEGORIES) for category in source['categories'])
            for lang in ['ht','en']:assert source['title'][lang] and source['summary'][lang]
    return registry, enrichment

def portrait(person, enrichment, lang, hero=False):
    entry = enrichment['profiles'].get(person['id'], {})
    if entry.get('ale_vote'):
        path = esc(entry['ale_vote']['path'], quote=True)
        alt = esc(t('ale_vote_alt', lang).format(name=person['name']), quote=True)
        loading = 'fetchpriority="high"' if hero else 'loading="lazy"'
        return f'<img src="{path}" alt="{alt}" width="600" height="600" {loading} decoding="async">'
    image=entry.get('portrait')
    if image:
        path=esc(image['path'],quote=True)
        # Lazy gallery images load only when visible; a noscript copy preserves native access.
        srcset=esc(', '.join(f'{v["path"]} {v["width"]}w' for v in image['variants']),quote=True)
        sizes='(max-width:360px) 85px, (max-width:650px) 95px, 185px' if hero else PORTRAIT_SIZES
        attrs=f'srcset="{srcset}" sizes="{sizes}" src="{path}"' if hero else f'data-portrait-srcset="{srcset}" data-portrait-sizes="{sizes}" data-portrait-src="{path}"'
        tag=f'<img {attrs} alt="{esc(person["name"],quote=True)}" width="320" height="400" decoding="async" style="object-position:{esc(image.get("position","50% 50%"),quote=True)}"'+(' fetchpriority="high"' if hero else '')+'>'
        if not hero:tag+=f'<noscript><img srcset="{srcset}" sizes="{sizes}" src="{path}" alt="{esc(person["name"],quote=True)}" width="320" height="400" loading="lazy"></noscript>'
        return tag
    initials=''.join(part[0] for part in [person['given_name'],person['surname']] if part)
    return f'<span class="candidate-initials" aria-hidden="true">{esc(initials)}</span><span class="photo-pending">{label("photo_pending",lang)}</span>'

def shell(lang,title,description,path,body,profile=False,metadata=None):
    route=path.removeprefix('/en') if lang=='en' else path
    alternate=('/en'+route) if lang=='ht' else route
    ht=route;en='/en'+route
    nav=''.join(f'<a href="{url}"'+(' aria-current="page"' if key=='directory_title' else '')+f'>{label(key,lang)}</a>' for key,url in [('elections',prefix(lang)),('directory_title',directory(lang)),('education',prefix(lang)+'education.html'),('about',prefix(lang)+'about.html')])
    structured={'@context':'https://schema.org','@type':'WebPage','name':title,'description':description,'url':SITE+path,'inLanguage':lang,'dateModified':CANDIDATE_REVISION,'isPartOf':{'@id':SITE+'/#website'},'publisher':{'@type':'Organization','@id':SITE+'/#organization','name':'Ayiti Sitwayen'}}
    if metadata:structured.update(metadata)
    preview_image=structured.get('about',{}).get('image') or SITE+'/logo.png'
    preview_alt=structured.get('about',{}).get('name','Ayiti Sitwayen') if preview_image!=SITE+'/logo.png' else 'Ayiti Sitwayen'
    return f'''<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)} | Ayiti Sitwayen</title><meta name="description" content="{esc(description,quote=True)}"><meta name="theme-color" content="#ffffff"><meta property="og:title" content="{esc(title,quote=True)}"><meta property="og:description" content="{esc(description,quote=True)}"><meta property="og:url" content="{SITE}{path}"><meta property="og:type" content="website"><meta property="og:image" content="{esc(preview_image,quote=True)}"><meta property="og:image:alt" content="{esc(preview_alt,quote=True)}"><meta name="twitter:card" content="summary_large_image"><meta name="twitter:image" content="{esc(preview_image,quote=True)}"><meta name="twitter:image:alt" content="{esc(preview_alt,quote=True)}"><link rel="canonical" href="{SITE}{path}"><link rel="alternate" hreflang="ht" href="{SITE}{ht}"><link rel="alternate" hreflang="en" href="{SITE}{en}"><link rel="alternate" hreflang="x-default" href="{SITE}{ht}"><link rel="icon" href="/favicon.png"><link rel="stylesheet" href="/styles.css?v=3"><link rel="stylesheet" href="/theme.css?v=3"><link rel="stylesheet" href="/candidate-directory.css?v=10"><script type="application/ld+json">{compact(structured)}</script></head><body class="candidate-site"><a class="skip-link" href="#kontni">{label('skip',lang)}</a><nav class="navbar"><div class="container"><a class="nav-brand" href="{prefix(lang)}"><img src="/logo.webp" class="logo" alt="Ayiti Sitwayen" width="300" height="200"></a><button class="nav-toggle" aria-label="{label('menu',lang)}" aria-expanded="false" aria-controls="navLinks">☰</button><div class="nav-links" id="navLinks">{nav}<a class="lang-switch" href="{alternate}" lang="{'en' if lang=='ht' else 'ht'}">{'EN' if lang=='ht' else 'HT'}</a></div></div></nav>{body}<footer class="candidate-footer container"><a href="{prefix(lang)}">Ayiti Sitwayen</a><p>{label('independent',lang)}</p><a href="{prefix(lang)}about.html#contact">{label('correction',lang)}</a></footer><script type="application/json" id="candidate-copy">{compact({key:value[lang] for key,value in COPY.items()})}</script><script src="/candidate-common.js?v=6" defer></script><script src="/candidate-{'web' if profile else 'directory'}.js?v={'6' if profile else '9'}" defer></script></body></html>'''

POSITION_KEYS={'Titulaire':'titulaire','1er Adjoint':'first_deputy','2ème Adjoint':'second_deputy','3ème Adjoint':'third_deputy','4ème Adjoint':'fourth_deputy','5ème Adjoint':'fifth_deputy','6ème Adjoint':'sixth_deputy','7ème Adjoint':'seventh_deputy','8ème Adjoint':'eighth_deputy'}
def registration_position(person,lang):return t(POSITION_KEYS[person['position']],lang) if person['position'] in POSITION_KEYS else person['position']

def card(person,enrichment,lang):
    entry=enrichment['profiles'].get(person['id'],{})
    image=entry.get('portrait')
    credit=f'<p class="candidate-card-photo-credit">{label("photo_credit",lang)}: {esc(image["credit"])}</p>' if image else ''
    if entry.get('ale_vote'):
        caption = label('ale_vote_caption' if image else 'ale_vote_unconfirmed', lang)
        credit = f'<p class="candidate-card-photo-credit">{caption}</p>'
    names=[alias['name'] for alias in enrichment['profiles'].get(person['id'],{}).get('name_variants',[])]
    aliases='<p class="candidate-card-alias">'+label('names_in_sources',lang)+': '+esc(' · '.join(names))+'</p>' if names else ''
    return f'''<article class="candidate-card"><a class="candidate-card-link" href="{profile_url(person,lang)}#information-web" aria-label="{esc(person['name'],quote=True)} — {label('view_web',lang)}"><div class="candidate-photo">{portrait(person,enrichment,lang)}<span class="photo-open" aria-hidden="true">↗</span></div>{credit}<div class="candidate-card-info"><p class="candidate-card-office">{label(person['office'],lang)} · {esc(person['party'])}</p><h2>{esc(person['name'])}</h2>{aliases}<p class="candidate-card-place">{esc(' · '.join(person['locality']))}</p><p class="candidate-card-position">{label('position',lang)}: {esc(registration_position(person,lang))}</p><span class="candidate-status">{label(person['status'],lang)}</span><span class="candidate-card-cta">{label('view_web',lang)} <span aria-hidden="true">↗</span></span></div></a></article>'''

def page_navigation(lang,page,count,page_url):
    page_label=label("page",lang)
    targets={1, (1+page)//2, page-1, page, page+1, (page+count+1)//2, count}
    links=[]
    previous=0
    for target in sorted(t for t in targets if 1 <= t <= count):
        if target-previous > 1:
            links.append('<span aria-hidden="true">…</span>')
        if target==page:
            links.append(f'<span aria-current="page">{page_label} {page} {label("of",lang)} {count}</span>')
        else:
            url=page_url(target)
            caption=label("previous",lang) if target==page-1 else label("next",lang) if target==page+1 else str(target)
            links.append(f'<a href="{url}" class="candidate-button secondary" aria-label="{caption} · {page_label} {target}">{caption}</a>')
        previous=target
    return f'<nav class="candidate-pagination" aria-label="{page_label}">'+''.join(links)+'</nav>'

def pagination(lang,office,page,total):
    base=directory(lang)+office+'/'
    def page_url(target):
        if target==1:
            return directory(lang) if office=='president' else base
        return f'{base}page-{target}.html'
    return page_navigation(lang,page,max(1,(total+PAGE_SIZE-1)//PAGE_SIZE),page_url)

def directory_page(lang,registry,enrichment,office='president',page=1,main=True):
    people=[p for p in registry['candidates'] if office=='all' or p['office']==office]
    current=people[(page-1)*PAGE_SIZE:page*PAGE_SIZE]
    options=lambda pairs:''.join(f'<option value="{esc(value,quote=True)}">{esc(text)}</option>' for value,text in pairs)
    tabs=''.join(f'<a href="{directory(lang)}{key}/" data-office="{key}" class="office-tab'+(' active' if key==office else '')+'"'+(' aria-current="page"' if key==office else '')+f'>{label(key,lang)} <span>{registry["office_counts"].get(key,registry["total"]):,}</span></a>' for key in ['all']+list(OFFICES.values()))
    photos=sum(bool(enrichment['profiles'].get(p['id'],{}).get('portrait')) for p in people)
    photo_count=esc(t('photo_coverage',lang).format(count=f'{photos:,}',total=f'{len(people):,}'))
    photo_link=esc(directory(lang)+'?office='+office+'&photo=available',quote=True)
    filters=f'''<form class="candidate-search" id="candidate-search" hidden><div class="candidate-search-line"><label for="candidate-query">{label('search',lang)}</label><div><input id="candidate-query" name="q" type="search" autocomplete="off"><button class="candidate-button" type="submit">{label('search_button',lang)} <span aria-hidden="true">↗</span></button></div></div><button class="candidate-clear" id="candidate-filter-toggle" type="button" aria-expanded="false" aria-controls="candidate-filters">{label('more_filters',lang)} +</button><div class="candidate-filters" id="candidate-filters" hidden><label>{label('department',lang)}<select name="department"><option value="">{label('all_departments',lang)}</option></select></label><label>{label('commune',lang)}<select name="place"><option value="">{label('all_communes',lang)}</option></select></label><label>{label('party',lang)}<select name="party"><option value="">{label('all_parties',lang)}</option></select></label><label>{label('status',lang)}<select name="status">{options([('',t('all_statuses',lang))]+[(k,t(k,lang)) for k in ['preliminary','validated','withdrawn','rejected']])}</select></label><label>{label("portrait_filter",lang)}<select name="photo"><option value="">{label("all_portraits",lang)}</option><option value="available">{label("available_portraits",lang)}</option></select></label><button type="reset" class="candidate-clear">{label('clear',lang)}</button></div></form>'''
    fallback=''.join(f'<a href="{directory(lang)}{key}/">{label(key,lang)}</a>' for key in OFFICES.values())
    name_index=''
    if office=='president' and page==1:
        names=''.join(f'<li><a href="{profile_url(person,lang)}">{esc(person["name"])}</a> · {esc(person["party"])}</li>' for person in people)
        name_index=f'<details class="candidate-name-index"><summary>{label("presidential_name_index",lang)} ({len(people)})</summary><ul>{names}</ul></details>'
    body=f'''<main id="kontni" class="candidate-main container" data-directory-office="{office}" data-directory-page="{page}"><div class="candidate-intro"><p class="candidate-kicker">AYITI SITWAYEN <span>—</span> {label('election',lang)}</p><h1>{label('heading',lang)}</h1><p class="candidate-lead">{label('intro',lang)}</p></div><aside class="candidate-registration-note"><span class="candidate-status">{label('preliminary',lang)}</span><p>{label('status_note',lang)}</p><small>{label('snapshot',lang)} <time datetime="{registry['reviewed_at']}">{registry['reviewed_at']}</time> · {registry['total']:,} {label('records',lang)} · {label('source',lang)}: KEP / CEP</small></aside><nav class="candidate-office-tabs" aria-label="{label('office',lang)}">{tabs}</nav>{filters}{name_index}<div class="candidate-results-bar"><p id="candidate-count" role="status" aria-live="polite">{len(people):,} {label('results',lang)}</p><p class="candidate-photo-coverage"><span id="candidate-photo-count">{photo_count}</span><a href="{photo_link}" id="candidate-show-portraits" hidden>{label("available_portraits",lang)} →</a></p></div><p id="candidate-load-error" role="alert" hidden>{label('load_error',lang)} <button type="button" class="candidate-clear" id="candidate-retry">{label('retry',lang)}</button></p><div class="candidate-grid" id="candidate-results">{''.join(card(p,enrichment,lang) for p in current)}</div><div id="candidate-pagination">{pagination(lang,office,page,len(people))}</div><details class="candidate-browse"><summary>{label('browse_office',lang)}</summary><p>{label('browse_note',lang)}</p><div>{fallback}</div></details><p class="candidate-coverage">{label('coverage',lang)}</p><a class="candidate-text-link" href="{prefix(lang)}candidates.html">{label('learn',lang)} ↗</a></main>'''
    if main:
        # Keep earlier snapshots discoverable without mixing them into the current results.
        snapshots={}
        for person in registry.get('retained_candidates', []):
            snapshots.setdefault(person['last_observed_at'], []).append(person)
        sections=[]
        for date, members in sorted(snapshots.items(), reverse=True):
            people_by_name=sorted(members, key=lambda member: member['name'].casefold())
            items=''.join(f'<li><a href="{profile_url(member,lang)}">{esc(member["name"])}</a></li>' for member in people_by_name)
            sections.append(f'<details class="candidate-browse"><summary>{label("last_observed",lang)} <time datetime="{esc(date)}">{esc(date)}</time> · {len(members)} {label("records",lang)}</summary><ul>{items}</ul></details>')
        body=body.removesuffix('</main>')+''.join(sections)+'</main>'
    path=directory(lang) if main else directory(lang)+office+('/' if page==1 else f'/page-{page}.html')
    canonical=directory(lang) if office=='president' and page==1 else path
    pages=max(1,(len(people)+PAGE_SIZE-1)//PAGE_SIZE)
    title=seo('all_title' if office=='all' else 'directory_title',lang,office=t(office,lang))
    if page>1:title+=' · '+t('page',lang)+' '+str(page)
    description=seo('all_description' if office=='all' else 'directory_description',lang,count=f'{len(people):,}',office=t(office,lang),page_label=t('page',lang),page=page,pages=pages)
    metadata={'@type':'CollectionPage','dateModified':modified(registry),'breadcrumb':breadcrumbs(lang,[(t('directory_title',lang),directory(lang))]),'mainEntity':{'@type':'ItemList','numberOfItems':len(current),'itemListElement':[{'@type':'ListItem','position':(page-1)*PAGE_SIZE+index,'item':{'@type':'WebPage','name':p['name'],'url':SITE+profile_url(p,lang)}} for index,p in enumerate(current,1)]}}
    return path,shell(lang,title,description,canonical,body,metadata=metadata)

def sources_for(person,registry,enrichment):
    official={'id':'cep-registration','type':'official','format':'record','categories':['public_records'],'title':COPY['registry_title'],'summary':COPY['registry_summary'],'publisher':'Conseil Électoral Provisoire (KEP / CEP)','url':registry['source_url'],'published_at':None,'reviewed_at':registry['reviewed_at'],'review_status':'reviewed','native':True}
    if person.get('not_observed_at'):
        official['reviewed_at'] = person['last_observed_at']
        official['summary'] = {lang: t('not_observed_note', lang).format(reviewed_at=person['not_observed_at'], last_observed_at=person['last_observed_at']) for lang in ['ht', 'en']}
    entry=enrichment['profiles'].get(person['id'],{});relations=entry.get('source_relations',{})
    sources=[dict(source,relation=relations.get(source['id'])) for source in entry.get('sources',[])]
    sources.sort(key=lambda source:source.get('published_at') or source.get('event_date') or source.get('event_year') or '',reverse=True)
    return [official]+sources

def source_years(source):
    values=[source.get('published_at'),source.get('event_date'),source.get('event_year')]
    if source.get('native'):values.append(source.get('reviewed_at'))
    return sorted({value[:4] for value in values if value and re.match(r'^\d{4}',value)}) or ['unknown']

def archive_url(person,lang,year='all',page=1):
    base=profile_url(person,lang)+'archive/'+('' if year=='all' else year+'/')
    return base if page==1 else base+f'page-{page}.html'

def source_card(source,lang,person):
    kind=label(source['type'],lang)+' · '+label('format_'+source['format'],lang)
    if source.get('editorial_level')=='index':kind+=' · '+label('index_entry',lang)
    notes=''
    if source.get('relation')=='mention':notes+=f'<p class="source-relationship">{label("mention_note",lang)}</p>'
    elif source.get('relation') in ['candidate_channel','archive_context','candidate_authored','candidate_coauthored']:notes+=f'<p class="source-relationship">{label("relation_"+source["relation"],lang)}</p>'
    if source.get('access')=='account':notes+=f'<p class="source-access-note">{label("source_account_note",lang)}</p>'
    if source.get('availability')=='archived_page_only':notes+=f'<p class="source-access-note">{label("video_archive_note",lang)}</p>'
    if source.get('event_date') or source.get('event_year'):notes+=f'<p class="source-date">{label("event_date",lang)}: {esc(source.get("event_date") or source["event_year"])}</p>'
    link=profile_url(person,lang)+'#registration' if source.get('native') else safe_url(source['url'])
    return f'''<article class="candidate-source-card" data-source-id="{source['id']}" data-source-type="{source['type']}" data-source-date="{source.get('published_at') or ''}"><div><span class="source-type">{kind}</span><span>{esc(source.get('published_at') or t('date_unknown',lang))}</span></div><h3>{esc(source['title'][lang])}</h3><p>{esc(source['summary'][lang])}</p><p class="source-publisher">{label('source',lang)}: {esc(source['publisher'])}</p>{notes}<a href="{esc(link,quote=True)}"{'' if source.get('native') else ' target="_blank" rel="noopener noreferrer"'}>{label('registry_title' if source.get('native') else 'original',lang)} ↗</a><a class="source-preview-link" hidden href="{profile_url(person,lang)}#source={quote(source['id'])}">{label('view_web',lang)} →</a></article>'''

def archive_page(lang,person,sources,year='all',page=1):
    rows=sources if year=='all' else [source for source in sources if year in source_years(source)]
    current=rows[(page-1)*24:page*24];pages=max(1,(len(rows)+23)//24)
    years=sorted({year for source in sources for year in source_years(source)},reverse=True)
    links=''.join(f'<a href="{archive_url(person,lang,value)}"'+(' aria-current="page"' if value==year else '')+f'>{label("all_years",lang) if value=="all" else label("unknown_year",lang) if value=="unknown" else esc(value)}</a>' for value in ['all']+years)
    pagination=page_navigation(lang,page,pages,lambda target: archive_url(person,lang,year,target))
    body=f'<main id="kontni" class="candidate-main container"><a class="candidate-back" href="{profile_url(person,lang)}#information-web">← {label("archive_back",lang)}</a><p class="candidate-kicker">{esc(person["name"])} · {len(rows):,} {label("sources",lang)}</p><h1>{label("archive",lang)}'+(' · '+(t('unknown_year',lang) if year=='unknown' else year) if year!='all' else '')+f'</h1><p class="candidate-coverage">{label("history_scope",lang)}</p><nav class="candidate-archive-years" aria-label="{label("archive_year",lang)}">{links}</nav><div class="candidate-source-list">'+''.join(source_card(source,lang,person) for source in current)+f'</div>{pagination}</main>'
    path=archive_url(person,lang,year,page)
    year_label=t('all_years',lang) if year=='all' else t('unknown_year',lang) if year=='unknown' else year
    values={'name':person['name'],'archive':t('archive',lang),'year':year_label,'page_label':t('page',lang),'page':page,'pages':pages,'count':f'{len(rows):,}'}
    metadata={'@type':'CollectionPage','about':{'@type':'Person','name':person['name'],'identifier':person['id']},'dateModified':max([CANDIDATE_REVISION]+[s['reviewed_at'] for s in sources]),'breadcrumb':breadcrumbs(lang,[(t('directory_title',lang),directory(lang)),(person['name'],profile_url(person,lang)),(year_label,path)]),'mainEntity':{'@type':'ItemList','numberOfItems':len(current),'itemListElement':[{'@type':'ListItem','position':(page-1)*24+index,'item':{'@type':'WebPage','name':s['title'][lang],'url':SITE+profile_url(person,lang)+'#registration' if s.get('native') else s['url']}} for index,s in enumerate(current,1)]}}
    return path,shell(lang,seo('archive_title',lang,**values),seo('archive_description',lang,**values),path,body,metadata=metadata)

def related_editorial(person,lang):
    articles=[article for article in EDITORIAL['articles'] if article['status']=='published' and person['id'] in article['candidate_ids']]
    if not articles and person['office']!='president':return ''
    copy=EDITORIAL['copy']
    rows=''.join('<li><span>'+esc(copy[article['kind']][lang])+'</span><a href="'+prefix(lang)+'elections/analysis/'+article['slug']+'/">'+esc(article['title'][lang])+'</a></li>' for article in articles)
    compare='<p><a href="'+prefix(lang)+'elections/analysis/comparisons/?first='+person['id']+'">'+esc(copy['comparison_title'][lang])+' →</a></p>' if person['office']=='president' else ''
    return '<section class="candidate-editorial" aria-labelledby="candidate-editorial-title"><h2 id="candidate-editorial-title">'+esc(copy['related'][lang])+'</h2>'+compare+'<ul>'+rows+'</ul></section>'

def profile_page(lang,person,registry,enrichment):
    entry=enrichment['profiles'].get(person['id'],{});sources=sources_for(person,registry,enrichment)
    image=entry.get('portrait');credit=''
    if image:
        credit=f'<p class="candidate-photo-credit">{label("photo_credit",lang)}: <a href="{esc(safe_url(image["source_url"]),quote=True)}" target="_blank" rel="noopener noreferrer">{esc(image["credit"])}</a> · {esc(image["context"][lang])}</p>'
    if entry.get('ale_vote'):
        item = entry['ale_vote']
        link = f'<a href="{esc(item["source"], quote=True)}" rel="noreferrer">Ale Vote</a>'
        note = label('ale_vote_note' if image else 'ale_vote_identity_note', lang)
        if reference := item.get('reference_photo'):
            note = (label('ale_vote_reference',lang) + ' '
                    + f'<a href="{esc(reference["url"],quote=True)}">{esc(reference["credit"])}</a>.')
            if reference.get('license_url'):
                note += f' <a href="{esc(reference["license_url"],quote=True)}">{esc(reference["license"])}</a>.'
        credit = f'<p class="candidate-photo-credit">{label("ale_vote_publisher",lang)} {link}. {note}</p>'
        if image:
            credit += (f'<p class="candidate-photo-credit"><a href="{esc(image["path"], quote=True)}">'
                       f'{label("ale_vote_verified_photo",lang)}</a> · '
                       f'<a href="{esc(image["source_url"], quote=True)}">{esc(image["credit"])}</a></p>')
    name_variants=entry.get('name_variants',[])
    named_sources={source['id']:source for source in sources}
    alias_links=' · '.join(f'<a href="{esc(named_sources[alias["source_id"]]["url"],quote=True)}" target="_blank" rel="noopener noreferrer">{esc(alias["name"])}</a>' for alias in name_variants)
    alias_html=f'<p class="candidate-published-names">{label("names_in_sources",lang)}: {alias_links}</p>' if name_variants else ''
    snapshot_at = person.get('last_observed_at', registry['reviewed_at'])
    snapshot_label = label('last_observed' if person.get('not_observed_at') else 'snapshot', lang)
    retained_note = ('<aside class="candidate-registration-note candidate-retained-note"><p>' + esc(t('not_observed_note', lang).format(reviewed_at=person['not_observed_at'], last_observed_at=person['last_observed_at'])) + '</p></aside>') if person.get('not_observed_at') else ''
    position=POSITION_KEYS.get(person['position'])
    facts=[('office',t(person['office'],lang)),('party',person['party']),('position',t(position,lang) if position else person['position']),('place',' · '.join(person['locality']))]
    fact_html=''.join(f'<div><dt>{label(key,lang)}</dt><dd>{esc(value)}</dd></div>' for key,value in facts)
    archive=''.join(source_card(source,lang,person) for source in sources[:24])
    if len(sources)>24:archive+=f'<p class="candidate-coverage">{label("archive_recent",lang)} <a href="{archive_url(person,lang)}">{label("full_archive",lang)} ({len(sources):,}) →</a></p>'
    types=''.join(f'<option value="{key}">{label(key,lang)}</option>' for key in ['official','journalism','campaign_source','social_source','opinion','archive_source'])
    data={'id':person['id'],'name':person['name'],'registration':[{'label':t(key,lang),'value':value} for key,value in facts]+[{'label':t('status',lang),'value':t(person['status'],lang)}],'sources':sources[:24],'total_sources':len(sources),'topic_counts':{key:sum(key in source['categories'] for source in sources) for key,_ in CATEGORIES},'years':sorted({year for source in sources for year in source_years(source)},reverse=True),'source_catalog_url':('/data/candidate-public/archives/'+person['id']+'.json?v='+hashlib.sha256(compact(sources).encode()).hexdigest()[:12]) if len(sources)>24 else None,'categories':[{ 'key':key,'label':t(key,lang),'icon':icon} for key,icon in CATEGORIES]}
    body=f'''<main id="kontni" class="candidate-main candidate-profile container"><a class="candidate-back" href="{directory(lang)}" id="candidate-back">← {label('back',lang)}</a>{retained_note}<section class="candidate-profile-intro" id="registration"><div class="candidate-profile-portrait"><div class="candidate-photo">{portrait(person,enrichment,lang,True)}</div>{credit}</div><div class="candidate-profile-heading"><p class="candidate-kicker">{label('election',lang)} · {label(person['office'],lang)}</p><h1>{esc(person['name'])}</h1>{alias_html}<p class="candidate-status">{label(person['status'],lang)}</p><dl class="candidate-facts">{fact_html}</dl><p class="candidate-snapshot">{snapshot_label} <time datetime="{snapshot_at}">{snapshot_at}</time> · {label('source',lang)}: KEP / CEP</p><p class="candidate-status-explanation">{label('status_note',lang)}</p><a class="candidate-text-link" id="candidate-open-web" href="#information-web" hidden>{label("view_web",lang)} ↓</a><button class="candidate-clear" id="candidate-share" type="button" hidden>{label('share',lang)} ↗</button><span id="candidate-share-status" role="status"></span></div></section><section class="candidate-web-section" id="information-web" aria-labelledby="web-title" hidden><div class="candidate-web-heading"><div><p class="candidate-kicker">{esc(person['name'])} · {len(sources)} {label('sources',lang)}</p><p class="candidate-status">{label(person["status"],lang)}</p><h2 id="web-title">{label('the_web',lang)}</h2></div><a href="#source-archive" class="candidate-text-link">{label('archive',lang)} ↓</a></div><div class="candidate-web-toolbar"><button type="button" class="candidate-clear" id="web-back" hidden>← {label('topics',lang)}</button><p id="web-breadcrumb">{label('web_hint',lang)}</p><div id="web-pages" hidden><button type="button" id="web-previous" aria-label="{label('previous',lang)}">←</button><span id="web-page-count"></span><button type="button" id="web-next" aria-label="{label('next',lang)}">→</button></div></div><div class="candidate-web-layout"><div id="web-stage" role="group" aria-label="{label('web_label',lang)}"><svg id="web-threads" aria-hidden="true"></svg><a class="web-centre" href="#registration" aria-label="{esc(person['name'],quote=True)}">{f'<img src="{esc(image["web_path"],quote=True)}" alt="" width="192" height="192" decoding="async">' if image else '<span aria-hidden="true">'+esc(''.join(p[0] for p in [person['given_name'],person['surname']] if p))+'</span>'}</a><div id="web-nodes"></div></div><aside class="candidate-preview" id="web-preview" aria-live="polite" aria-label="{label('the_web',lang)}"><div id="web-preview-empty"><span class="preview-web-symbol" aria-hidden="true">✧</span><h3>{label('preview_empty',lang)}</h3><p>{label('preview_hint',lang)}</p></div><div id="web-preview-content" hidden><button type="button" id="web-close" aria-label="{label('close_preview',lang)}">×</button><p class="source-type" id="web-preview-type"></p><h3 id="web-preview-title"></h3><p id="web-preview-summary"></p><p class="source-publisher" id="web-preview-publisher"></p><p class="source-date" id="web-preview-date"></p><div id="web-preview-action"></div><div id="web-video"></div></div></aside></div></section><section class="candidate-archive" id="source-archive" aria-labelledby="archive-title"><div class="candidate-web-heading"><div><p class="candidate-kicker">{len(sources)} {label('sources',lang)}</p><h2 id="archive-title">{label('archive',lang)}</h2></div><div class="candidate-archive-filters" hidden><label>{label('source_type',lang)}<select id="source-type-filter"><option value="">{label('all_types',lang)}</option>{types}</select></label><label>{label('timeline',lang)}<select id="source-date-sort"><option value="newest">{label('newest',lang)}</option><option value="oldest">{label('oldest',lang)}</option></select></label></div></div><div class="candidate-source-list">{archive}</div><p class="candidate-coverage">{label('coverage',lang)}</p></section><script type="application/json" id="candidate-profile-data">{compact(data)}</script></main>'''
    websites=entry.get('websites',[])
    if websites:
        rows=[]
        for website in websites:
            source=named_sources[website['source_id']]
            rows.append('<li><a href="'+esc(safe_url(website['url']),quote=True)+'" target="_blank" rel="noopener noreferrer">'+label(website['kind'],lang)+' · '+esc(urlparse(website['url']).hostname)+'</a><p>'+label('website_checked',lang)+': <time datetime="'+website['checked_at']+'">'+website['checked_at']+'</time> · <a href="'+esc(safe_url(source['url']),quote=True)+'" target="_blank" rel="noopener noreferrer">'+label('website_basis',lang)+'</a></p>'+('<p>'+label(website['note_key'],lang)+'</p>' if website.get('note_key') else '')+'</li>')
        block='<section class="candidate-official-websites" aria-labelledby="candidate-websites-title"><h2 id="candidate-websites-title">'+label('candidate_websites',lang)+'</h2><p>'+label('candidate_websites_note',lang)+'</p><ul>'+''.join(rows)+'</ul></section>'
        body=body.replace('<section class="candidate-web-section"',block+'<section class="candidate-web-section"',1)
    editorial_links=related_editorial(person,lang)
    if editorial_links:
        marker='<section class="candidate-web-section"'
        assert marker in body
        body=body.replace(marker,editorial_links+marker,1)
    place=seo('country',lang) if person['office']=='president' else person['locality'][-1]
    values={'name':person['name'],'office':t(person['office'],lang),'place':place,'party':person['party'],'status':t(person['status'],lang)}
    entity={'@type':'Person','name':person['name'],'identifier':person['id']}
    person_websites=[w['url'] for w in websites if w['kind'] in ('campaign_website','personal_website')]
    if person_websites:entity['sameAs']=person_websites
    if image:entity['image']=SITE+image['path']
    if name_variants:entity['alternateName']=[alias['name'] for alias in name_variants]
    metadata={'about':entity,'dateModified':profile_modified(registry,person,sources),'breadcrumb':breadcrumbs(lang,[(t('directory_title',lang),directory(lang)),(person['name'],profile_url(person,lang))])}
    title=seo('profile_title',lang,**values)
    if person.get('not_observed_at'):title+=' · '+t('snapshot',lang)+' '+person['last_observed_at']
    return shell(lang,title,seo('profile_description',lang,**values),profile_url(person,lang),body,True,metadata)

def outputs(registry,enrichment):
    catalog=[]
    for p in registry['candidates']:
        image=enrichment['profiles'].get(p['id'],{}).get('portrait')
        catalog.append({**{key:p[key] for key in ['id','name','office','party','locality','position','status']},**({'name_variants':[alias['name'] for alias in enrichment['profiles'][p['id']]['name_variants']]} if enrichment['profiles'].get(p['id'],{}).get('name_variants') else {}),'initials':p['given_name'][0]+p['surname'][0],'portrait':{'path':image['path'],'position':image.get('position','50% 50%'),'variants':image['variants'],'sizes':PORTRAIT_SIZES,'credit':image['credit']} if image else None})
        published = enrichment['profiles'].get(p['id'], {}).get('ale_vote')
        if published:
            catalog[-1]['ale_vote'] = published['path']
    yield ROOT/'data/candidate-public/catalog.json',compact({'reviewed_at':registry['reviewed_at'],'candidates':catalog})
    for office in OFFICES.values():
        yield ROOT/f'data/candidate-public/catalog-{office}.json',compact({'reviewed_at':registry['reviewed_at'],'candidates':[row for row in catalog if row['office']==office]})
    maps={'profiles':[],'directory':[],'archives':[]}
    for lang in ['ht','en']:
        path,html=directory_page(lang,registry,enrichment)
        maps['directory'].append((path,modified(registry)));yield ROOT/path.strip('/')/'index.html',html
        for office in ['all']+list(OFFICES.values()):
            total=sum(office=='all' or p['office']==office for p in registry['candidates'])
            for page in range(1,max(1,(total+PAGE_SIZE-1)//PAGE_SIZE)+1):
                path,html=directory_page(lang,registry,enrichment,office,page,False)
                if office!='president' or page!=1:maps['directory'].append((path,modified(registry)))
                yield ROOT/path.strip('/')/('index.html') if path.endswith('/') else ROOT/path.strip('/'),html
        for person in registry['candidates'] + registry.get('retained_candidates', []):
            path=profile_url(person,lang)
            sources=sources_for(person,registry,enrichment)
            maps['profiles'].append((path,profile_modified(registry,person,sources)))
            yield ROOT/path.strip('/')/'index.html',profile_page(lang,person,registry,enrichment)
            sources=sources_for(person,registry,enrichment)
            if len(sources)>24:
                if lang=='ht':yield ROOT/f'data/candidate-public/archives/{person["id"]}.json',compact({'id':person['id'],'sources':sources})
                years=['all']+sorted({year for source in sources for year in source_years(source)},reverse=True)
                for year in years:
                    rows=sources if year=='all' else [source for source in sources if year in source_years(source)]
                    for page in range(1,max(1,(len(rows)+23)//24)+1):
                        route,html=archive_page(lang,person,sources,year,page)
                        maps['archives'].append((route,modified(registry,sources)))
                        yield ROOT/route.strip('/')/'index.html' if route.endswith('/') else ROOT/route.strip('/'),html
    for key,name in [('profiles','sitemap-candidates.xml'),('directory','sitemap-candidate-directory.xml'),('archives','sitemap-candidate-archives.xml')]:
        assert len({path for path,date in maps[key]})==len(maps[key])
        yield ROOT/name,sitemap(maps[key])

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true');args=parser.parse_args()
    registry,enrichment=load();changed=[];count=0
    for path,content in outputs(registry,enrichment):
        count+=1
        if count % 2000 == 0: print(f'Candidate build: checked {count} artifacts',flush=True)
        if not path.exists() or path.read_text(encoding='utf-8')!=content:
            changed.append(str(path.relative_to(ROOT)))
            if not args.check:path.parent.mkdir(parents=True,exist_ok=True);path.write_text(content,encoding='utf-8',newline='\n')
    if args.check and changed:raise SystemExit(f'{len(changed)} candidate artifacts need regeneration: '+', '.join(changed[:8]))
    print(f'Candidate build: {count} artifacts; {registry["total"]} reviewed registrations; {len(changed)} updated.')

if __name__=='__main__':main()
