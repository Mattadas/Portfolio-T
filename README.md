# Viešas investicijų portfelis

Statinė svetainė, kurioje viešai rodomas jūsų investicijų portfelis:

- **grąža** (laiku svertinė TWR ir pinigais svertinė XIRR), palyginimas su indeksu (pvz. MSCI World);
- **rizikos rodikliai**: Sharpe, Sortino, kintamumas, didžiausias nuosmukis, Calmar, beta, alfa;
- **portfelio vertės eurais** grafikas su įneštų sumų linija (matosi, kiek uždirbta);
- **skritulinė diagrama** su perjungimu: pagal pozicijas, sektorius, valiutas;
- **pozicijos** su svoriais, savikaina, nerealizuota grąža, **tikslinėmis kainomis** ir investavimo teze;
- **mėnesių grąžos lentelė**, **stebimų akcijų sąrašas (watchlist)** su pirkimo zona ir tikslu, **sandorių žurnalas**.

Jums tereikia redaguoti 3 CSV failus. Kainas kiekvieną darbo dienos vakarą automatiškai parsiunčia GitHub (iš Yahoo Finance), perskaičiuoja rodiklius ir atnaujina svetainę. Viskas nemokama.

```
config.json              ← nustatymai (pavadinimas, autorius, indeksas, ar rodyti sumas eurais)
data/transactions.csv    ← VISI sandoriai (pildote jūs)
data/positions.csv       ← turimų akcijų pavadinimai, tikslinės kainos, tezės (pildote jūs)
data/watchlist.csv       ← stebimos akcijos (pildote jūs)
data/portfolio.json      ← sugeneruojama automatiškai, nekeiskite
scripts/update.py        ← skaičiavimai
index.html, assets/      ← pati svetainė (dizainas ir kodas)
```

---

## 1. Paleidimas internete (vieną kartą, ~10 min.)

1. Susikurkite paskyrą [github.com](https://github.com).
2. Spauskite **New repository**, pavadinkite pvz. `portfelis`, pasirinkite **Public**, spauskite *Create*.
3. Spauskite **uploading an existing file** ir nutempkite visus šio aplanko failus bei aplankus (įskaitant `.github`). Spauskite *Commit changes*.
   > Jei paslėptas `.github` aplankas neįsikėlė: *Add file → Create new file*, pavadinimas `.github/workflows/update.yml`, įklijuokite turinį iš šio projekto.
4. **Settings → Pages → Build and deployment → Source: GitHub Actions**.
5. **Actions** skiltyje paspauskite *Atnaujinti portfelį ir svetainę* → **Run workflow**.
6. Po ~1 min. svetainė bus adresu `https://JŪSŲ-VARDAS.github.io/portfelis/`.

Nuosavas domenas (pvz. `mano-portfelis.lt`): *Settings → Pages → Custom domain*.

## 2. Kasdienis naudojimas

Viską galima daryti tiesiog naršyklėje GitHub puslapyje: atsidarote failą → pieštuko ikona → redaguojate → *Commit changes*. Kiekvienas pakeitimas automatiškai perskaičiuoja ir atnaujina svetainę (per ~1 min.).

### Naujas sandoris → `data/transactions.csv`

```
date,type,ticker,quantity,price,fee,currency,note
2026-12-08,BUY,AAPL,5,195.20,1.00,USD,Pirkau po ataskaitos
```

| Stulpelis | Reikšmė |
|---|---|
| `date` | data `YYYY-MM-DD` |
| `type` | `BUY` (pirkimas), `SELL` (pardavimas), `DIVIDEND` (dividendai), `DEPOSIT` (įnašas), `WITHDRAW` (išėmimas), `FEE` (sąskaitos mokestis), `INTEREST` (palūkanos) |
| `ticker` | **Yahoo Finance** simbolis (žr. žemiau) |
| `quantity` | kiekis (tik BUY/SELL; galima trupmena, pvz. `0.35`) |
| `price` | BUY/SELL – vieneto kaina; DIVIDEND/DEPOSIT/WITHDRAW/FEE/INTEREST – **visa suma** |
| `fee` | brokerio mokestis (nebūtina) |
| `currency` | valiuta, kuria sandoris įvykdytas ir kuria akcija kotiruojama Yahoo (`USD`, `EUR`, `DKK`, `GBp`…) |
| `note` | pastaba (rodoma viešai) |

- Dividendus įrašykite **grynąja suma** (po mokesčių), kurią gavote.
- `DEPOSIT` įrašyti nebūtina: jei pirkimui neužtenka grynųjų, programa laiko, kad tiek pinigų įnešėte tą dieną. Pardavimo pinigai lieka portfelyje kaip grynieji, kol neįrašote `WITHDRAW`.
- Akcijų skaidymai (splitai) įvertinami automatiškai – įrašykite sandorį taip, kaip jis tuo metu įvyko.

### Tikslinės kainos → `data/positions.csv`

```
ticker,name,target_price,sector,thesis
AAPL,Apple,260,Technologijos,Paslaugų segmento augimas
IWDA.AS,iShares Core MSCI World,,ETF / fondai,Ilgalaikis pagrindas
```
Atnaujinkite `target_price` kada tik norite. Tuščia = nerodoma.
`sector` – sektorius skritulinei diagramai (rašykite kaip norite). Jei paliksite tuščią, jis bus paimtas iš Yahoo Finance (išverstas į lietuvių kalbą); ETF bus priskirti „ETF / fondai“. Valiutų diagrama sudaroma automatiškai pagal stulpelį `currency` sandoriuose.

### Stebimų akcijų sąrašas → `data/watchlist.csv`

```
ticker,name,currency,target_price,buy_below,thesis,added
GOOGL,Alphabet,USD,230,170,Laukiu geresnės kainos,2025-09-01
```
`buy_below` – kaina, žemiau kurios svarstytumėte pirkti (svetainėje pažymima „✓ zonoje“). `added` – nuo kada stebite (rodoma, kiek kaina pasikeitė nuo tada).

### Tickerių pavyzdžiai (Yahoo Finance)

Ieškokite [finance.yahoo.com](https://finance.yahoo.com) – simbolis rodomas skliaustuose.

| Birža | Priesaga | Pavyzdys | Valiuta |
|---|---|---|---|
| JAV | – | `AAPL`, `MSFT` | USD |
| Nasdaq Vilnius | `.VS` | `IGN1L.VS`, `TEL1L.VS` | EUR |
| Talinas / Ryga | `.TL` / `.RG` | `LHV1T.TL` | EUR |
| Amsterdamas | `.AS` | `ASML.AS`, `IWDA.AS` | EUR |
| Xetra (Vokietija) | `.DE` | `SAP.DE`, `EUNL.DE` | EUR |
| Londonas | `.L` | `VUSA.L` | dažnai `GBp` (pensai) |
| Kopenhaga | `.CO` | `NOVO-B.CO` | DKK |

## 3. Nustatymai → `config.json`

| Laukas | Paaiškinimas |
|---|---|
| `site_title`, `author`, `subtitle`, `contact` | tekstai svetainėje |
| `base_currency` | kokia valiuta skaičiuojamas portfelis (`EUR`) |
| `benchmark` | lyginamasis indeksas: Yahoo tickeris, pavadinimas, valiuta |
| `risk_free_rate` | nerizikinga metinė norma Sharpe skaičiavimui (pvz. `0.02` = 2 %, ~ECB indėlių palūkanos) |
| `show_amounts` | `true` – rodoma portfelio vertė, jos grafikas eurais, pelnas, kiekiai; `false` – tik procentai ir svoriai (vertės eurais grafikas paslepiamas) |

> **Svarbu dėl privatumo.** Jei nenorite rodyti sumų, `show_amounts: false` paslepia sumas *svetainėje* (CSV failai į svetainę nekeliami). Tačiau jei GitHub repozitorija **vieša**, bet kas joje gali atsidaryti `transactions.csv` ir pamatyti kiekius. Jei sumos turi likti privačios, naudokite **privačią** repozitoriją: GitHub Pages iš privačios repozitorijos reikalauja mokamo GitHub Pro (~4 $/mėn.); nemokama alternatyva – privati repozitorija + [Cloudflare Pages](https://pages.cloudflare.com) arba Netlify (build komanda: `pip install -r requirements.txt && python scripts/update.py`).

## 4. Paleidimas savo kompiuteryje (nebūtina)

```bash
pip install -r requirements.txt
python scripts/update.py           # tikros kainos
python scripts/update.py --demo    # sugeneruotos kainos, be interneto
python -m http.server              # atsidarykite http://localhost:8000
```

## 5. Kaip skaičiuojama

- **TWR**: dienos grąža `r = NAV_t / (NAV_{t-1} + įnašai_t) − 1`, grąžos sudauginamos. Neiškreipiama įnašų/išėmimų.
- **XIRR**: vidinė grąžos norma pagal įnašų datas ir dabartinę vertę.
- **Sharpe** = (vid. dienos grąža − nerizikinga dienos norma) / dienos grąžų st. nuokrypis × √252.
- **Sortino** – vardiklyje tik neigiamų nukrypimų nuokrypis. **Calmar** = metinė grąža / |didž. nuosmukis|.
- **Beta, alfa, koreliacija, information ratio** – lyginant dienos grąžas su indeksu (indeksas su reinvestuotais dividendais).
- Savikaina – vidutinės kainos metodu (su mokesčiais). Valiutos – Yahoo dienos kursai (`USDEUR=X` ir pan.).
- Per trumpesnį nei metų laikotarpį CAGR nerodomas, o rizikos rodikliai preliminarūs.

## 6. Teisinis aspektas (verta žinoti)

Viešai skelbiant konkrečių akcijų tikslines kainas ir „pirkimo zonas“, tai gali būti laikoma **investavimo rekomendacija** pagal ES Piktnaudžiavimo rinka reglamentą (MAR, 20 str.) ir Deleguotąjį reglamentą 2016/958. Fiziniam asmeniui tai nedraudžiama, bet reikalaujama:

- aiškiai nurodyti, **kas** rekomenduoja (todėl `author` laukas);
- **atskleisti interesų konfliktus**, ypač kad pats turite tas akcijas (svetainėje tai padaryta: matomos pozicijos ir atsakomybės apribojimas);
- prie rekomendacijos rodyti datą ir pateikti informaciją objektyviai.

Venkite skelbti tikslinę kainą ir tuoj pat parduoti tą akciją kylant kainai: tai gali būti laikoma manipuliavimu rinka („scalping“). Jei kiltų abejonių, kreipkitės į Lietuvos banką (priežiūros institucija). Tai ne teisinė konsultacija.
