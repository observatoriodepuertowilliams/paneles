"""Actualización nocturna de los datos del panel del Observatorio de Turismo Sostenible de Puerto Williams.

Corre en GitHub Actions (.github/workflows/actualizar-datos.yml). Descarga las mismas fuentes abiertas
que el panel lee en línea y las guarda en datos/ para que el panel las use aunque la fuente falle:
  - datos/clima.json      Open-Meteo, reanálisis ERA5 (CC BY 4.0)
  - datos/wikipedia.json  Wikimedia, vistas mensuales por artículo (CC0)
  - datos/osm.json        OpenStreetMap vía Overpass (ODbL)
  - datos/planilla/*.csv  copia de la planilla viva del Observatorio (una por pestaña)
  - datos/revision.json   resultado de la revisión de la planilla y estado de cada fuente
El día 1 de cada mes guarda una copia fechada en datos/historico/AAAA-MM/.
Si la revisión de la planilla encuentra errores, termina con código 1 para que GitHub avise por correo.
"""
import csv, datetime as dt, io, json, os, shutil, sys, time, urllib.parse, urllib.request

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATOS = os.path.join(RAIZ, 'datos')
HOY = dt.date.today()
UA = {'User-Agent': 'ObservatorioPuertoWilliams/1.0 (observatoriodepuertowilliams.github.io; datos abiertos)'}

COORD = (-54.9358, -67.6063)
ARTICULOS = {
    'es': ['Puerto_Williams', 'Isla_Navarino', 'Dientes_de_Navarino'],
    'en': ['Puerto_Williams', 'Navarino_Island', 'Dientes_de_Navarino'],
    'de': ['Puerto_Williams', 'Navarino_(Insel)'],
    'fr': ['Puerto_Williams', 'Île_Navarino'],
}
OSM_Q = ('[out:json][timeout:25];(nwr["tourism"~"^(hotel|hostel|guest_house|apartment|camp_site|motel|chalet)$"](-54.975,-67.70,-54.90,-67.50);'
         'nwr["amenity"~"^(restaurant|cafe|bar|pub|fast_food)$"](-54.975,-67.70,-54.90,-67.50););out center tags;')
PLANILLA = '1KIf8sg94-SlaDVYMLMFfheVFjpsfFEGwbpY1BG9Kkcc'
PESTANAS = {'config': 717839912, 'mensual': 283698034, 'poblacion': 301601183, 'vias_2024_25': 741313488,
            'trekking': 533691786, 'paises': 1149780116, 'cruceros_temporadas': 557810509, 'sii_alojamiento': 1776006324}


def bajar(url, intentos=3, espera=20, timeout=90):
    ultimo = None
    for i in range(intentos):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            ultimo = e
        except Exception as e:  # noqa: BLE001
            ultimo = e
        time.sleep(espera * (i + 1))
    raise ultimo


def guardar(nombre, datos, fuente):
    with open(os.path.join(DATOS, nombre), 'w', encoding='utf-8') as f:
        json.dump({'generado': HOY.isoformat(), 'fuente': fuente, 'datos': datos}, f, ensure_ascii=False, separators=(',', ':'))


def clima():
    # mismo criterio que el panel: hasta el último día de hace dos meses (el reanálisis reciente es preliminar)
    fin = (HOY.replace(day=1) - dt.timedelta(days=1)).replace(day=1) - dt.timedelta(days=1)
    url = ('https://archive-api.open-meteo.com/v1/archive?latitude=%s&longitude=%s&start_date=2016-07-01&end_date=%s'
           '&daily=temperature_2m_mean,precipitation_sum,wind_speed_10m_max&timezone=America%%2FPunta_Arenas') % (COORD[0], COORD[1], fin.isoformat())
    j = json.loads(bajar(url))
    if len(j.get('daily', {}).get('time', [])) < 3000:
        raise ValueError('serie de clima incompleta')
    guardar('clima.json', j, 'Open-Meteo Historical Weather API (ERA5, Copernicus/ECMWF), CC BY 4.0')
    return 'ok: %d días hasta %s' % (len(j['daily']['time']), fin.isoformat())


def wikipedia():
    fin = HOY.replace(day=1) - dt.timedelta(days=1)
    out, n = {}, 0
    for idioma, arts in ARTICULOS.items():
        for a in arts:
            url = ('https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/%s.wikipedia/all-access/user/%s/monthly/20160701/%s'
                   % (idioma, urllib.parse.quote(a, safe=''), fin.strftime('%Y%m%d')))
            try:
                items = json.loads(bajar(url)).get('items', [])
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                items = []
            out[idioma + '|' + a] = items
            n += len(items)
            time.sleep(1)
    if n < 300:
        raise ValueError('serie de Wikipedia incompleta')
    guardar('wikipedia.json', out, 'Wikimedia REST API, vistas por artículo (usuarios, todos los dispositivos), CC0')
    return 'ok: %d meses-artículo hasta %s' % (n, fin.isoformat())


def osm():
    j = json.loads(bajar('https://overpass-api.de/api/interpreter?data=' + urllib.parse.quote(OSM_Q), timeout=120))
    if not j.get('elements'):
        raise ValueError('Overpass devolvió 0 elementos')
    guardar('osm.json', j, 'OpenStreetMap (Overpass API), ODbL')
    return 'ok: %d elementos' % len(j['elements'])


def planilla():
    carpeta = os.path.join(DATOS, 'planilla')
    os.makedirs(carpeta, exist_ok=True)
    problemas = []
    for nombre, gid in PESTANAS.items():
        url = 'https://docs.google.com/spreadsheets/d/%s/export?format=csv&gid=%s' % (PLANILLA, gid)
        txt = bajar(url).decode('utf-8')
        if txt.lstrip().lower().startswith(('<!doctype', '<html')):
            raise ValueError('la planilla no es pública')
        filas = list(csv.reader(io.StringIO(txt)))
        if len(filas) < 2:
            problemas.append('%s: sin filas de datos' % nombre)
        else:
            cab = [c.strip() for c in filas[0]]
            def es_num(v):
                try:
                    float(v.replace('.', '').replace(',', '.') if v.count(',') == 1 else v)
                    return True
                except ValueError:
                    return False
            for k, c in enumerate(cab):
                if not c:
                    continue
                vals = [(i, f[k].strip()) for i, f in enumerate(filas[1:], start=2) if k < len(f) and f[k].strip()]
                if len(vals) >= 5 and sum(es_num(v) for _, v in vals) / len(vals) >= 0.8:
                    for i, v in vals:
                        if not es_num(v):
                            problemas.append('%s fila %d, columna %s: "%s" no es un número' % (nombre, i, c, v))
            if nombre == 'mensual':
                kf = cab.index('fecha') if 'fecha' in cab else 0
                meses = sorted({f[kf].strip()[:7] for f in filas[1:] if len(f) > kf and len(f[kf].strip()) >= 7 and f[kf][:4].isdigit()})
                for a, b in zip(meses, meses[1:]):
                    ya, ma = int(a[:4]), int(a[5:7])
                    sig = '%04d-%02d' % (ya + (ma == 12), 1 if ma == 12 else ma + 1)
                    if b != sig:
                        problemas.append('mensual: falta el mes %s (salta de %s a %s)' % (sig, a, b))
        with open(os.path.join(carpeta, nombre + '.csv'), 'w', encoding='utf-8', newline='') as f:
            f.write(txt)
    return problemas


def main():
    os.makedirs(DATOS, exist_ok=True)
    estado, problemas = {}, []
    for nombre, fn in (('clima', clima), ('wikipedia', wikipedia), ('osm', osm)):
        try:
            estado[nombre] = fn()
        except Exception as e:  # noqa: BLE001  una fuente caída no detiene a las demás
            estado[nombre] = 'error: %s (se mantiene la copia anterior)' % e
    try:
        problemas = planilla()
        estado['planilla'] = 'ok' if not problemas else '%d observaciones' % len(problemas)
    except Exception as e:  # noqa: BLE001
        estado['planilla'] = 'error: %s (se mantiene la copia anterior)' % e
        problemas = ['No se pudo leer la planilla: %s' % e]
    with open(os.path.join(DATOS, 'revision.json'), 'w', encoding='utf-8') as f:
        json.dump({'fecha': HOY.isoformat(), 'fuentes': estado, 'observaciones_planilla': problemas}, f, ensure_ascii=False, indent=1)
    if HOY.day == 1 or os.environ.get('GUARDAR_HISTORICO') == '1':
        dest = os.path.join(DATOS, 'historico', HOY.strftime('%Y-%m'))
        os.makedirs(dest, exist_ok=True)
        for n in ('clima.json', 'wikipedia.json', 'osm.json', 'revision.json'):
            if os.path.exists(os.path.join(DATOS, n)):
                shutil.copy2(os.path.join(DATOS, n), dest)
        if os.path.isdir(os.path.join(DATOS, 'planilla')):
            shutil.copytree(os.path.join(DATOS, 'planilla'), os.path.join(dest, 'planilla'), dirs_exist_ok=True)
    print(json.dumps(estado, ensure_ascii=False, indent=1))
    if problemas:
        print('\nObservaciones de la planilla:\n- ' + '\n- '.join(problemas))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
