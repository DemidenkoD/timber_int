# ASAI-EVAL05 · AI System Assurance Card — Strona tytułowa & Zjazd 1

**Źródło:** PDF *AI System Assurance Card — strona tytułowa & zjazd 1* (ASAI-EVAL05)
**Grupa:** System wspierający supply chain
**System (jednym zdaniem):** *Asystent AI do analizy wpływu globalnych zdarzeń pogodowych na możliwości pozyskania drewna egzotycznego.*

> **Oznaczenia statusu:** `Z` = założenie · `CD` = częściowy dowód · `D` = dowód. Statusy poniżej wiernie odzwierciedlają stan zakreśleń w karcie ze Zjazdu 1.

---

## Członkowie zespołu

| Imię | Rola: czym się zajmuję | Czego oczekuję od kursu lub projektu |
|---|---|---|
| Dmytro Demidenko | Software Engineer | przygotowanie do analizy możliwości wprowadzenia AI do projektów z Clinical Trials |
| Adam Grochowalski | Database Solution Architect | przygotowania oceny rozwiązań AI pod kątem opłacalności wdrożenia oraz jego przydatności |
| Witold Michalak | IT Manager w korporacji sektora SDA | zwiększania wiedzy w zakresie profesjonalnego zarządzania projektami wykorzystującymi komponenty AI |
| Marcin Rutkowski | Data Architekt w projektach FinTech/Logistics | rozszerzenia kompetencji z projektowania kompletnych systemów wykorzystujących sztuczną inteligencję — od źródeł danych, przez modele AI, aż po integrację z procesami biznesowymi |

---

## A. Kontekst i pytanie decyzyjne

### A1. Polecenie wdrożenia *(→ KANWA 1 · Status: brak zakreślenia)*

> „Wdrażamy asystenta AI, który będzie monitorował prognozy i ekstremalne zdarzenia pogodowe we wskazanych regionach świata, aby identyfikować nowe możliwości pozyskiwania cennych gatunków drewna na potrzeby produkcji instrumentów muzycznych i luksusowych mebli.”

### A2. Hipoteza wartości `[MINIMUM]` *(→ KANWA 3 · Status: brak zakreślenia)*

Jeżeli asystent prawidłowo interpretuje prognozy i aktualne zdarzenia pogodowe we wskazanych lokalizacjach, to dla działu supply chain wzrośnie ilość pozyskiwanych materiałów, mierzone w metrach sześciennych, w horyzoncie 24 miesięcy, bez pogorszenia terminowości zaopatrzenia, rentowności zakupów oraz zgodności z przepisami dotyczącymi pozyskiwania drewna.

### A3. Zamierzone przeznaczenie

- **Służy do:** Identyfikowania potencjalnych możliwości pozyskania cennych gatunków drewna poprzez analizę ekstremalnych zjawisk pogodowych i innych zdarzeń naturalnych w zdefiniowanych regionach geograficznych.
- **Nie służy do:**
  1. Automatycznego podejmowania decyzji zakupowych ani zawierania transakcji z dostawcami.
  2. Potwierdzania rzeczywistej dostępności, ilości i jakości surowca bez weryfikacji przez pracowników Supply Chain (SC).
  3. Podejmowania decyzji o oddelegowaniu specjalistów d.s. zakupów na miejsce bez weryfikacji pracownika supply chain.

### A4. Pytanie decyzyjne `[MINIMUM]` *(→ NAGŁÓWEK KANWY)*

- **Pytanie:** Na jakich warunkach uruchomić asystenta do analizy prognoz i aktualnych zdarzeń pogodowych?
- **Adresat:** dyrektor d.s. zaopatrzenia
- **Termin decyzji:** Koniec I kwartału

### A5. Proces dziś i po zmianie *(→ KANWA 1)*

| Krok | Opis kroku | Kto dziś | Po zmianie | Czas lub koszt | Status |
|---|---|---|---|---|---|
| 1 | SC przegląda raporty pogodowe | Pracownik SC | AI | — | brak zakreślenia |
| 2 | SC sprawdza możliwość wystąpienia w okr. lokalizacji i intensywność | Pracownik SC | AI | — | brak zakreślenia |
| 3 | SC kontaktuje się z określonym organem w miejscu zdarzenia | Pracownik SC | człowiek | — | brak zakreślenia |
| 4 | Dyrektor SC deleguje specjalistę d.s. zakupów na miejsce | Dyrektor SC | człowiek | — | brak zakreślenia |
| 5 | *(pusty)* | — | — | — | brak zakreślenia |

- **Błędy i opóźnienia dziś** *(Status: brak zakreślenia)*: Brak trafnej identyfikacji zdarzenia i jego potencjalnego wpływu
- **Wolumen** *(Status: brak zakreślenia)*: Leady warte weryfikacji - średnio 8–10 / m-c
- **Punkt eskalacji do człowieka:** Każde rozpoznanie zdarzenia w lokalizacji o dużej lub bardzo dużej sile
- **Jak człowiek poprawia wynik AI i czy to jest zapisywane:** Pracownik SC zmienia kat. zdarzenia (np. huragan kat 3 -> kat 4)

### A6. Role *(→ KANWA 2 · Status: brak zakreślenia)*

| Rola | Kto | Ile osób | Uwagi |
|---|---|---|---|
| Korzysta z systemu | Pracownicy Supply Chain | 8–10 | — |
| Decyduje o dalszym prowadzeniu | Dyrektor ds. zaopatrzenia | 1 | — |
| Ponosi skutek błędu | Pracownicy Supply Chain | 8–10 | strata czasu na weryfikację błędnych leadów |
| Może zablokować wdrożenie | Dyrektor ds. zaopatrzenia | 1 | — |

### A7. Dane *(→ KANWA 4)*

- **Przypadek typowy:** W regionie Karnataka w Indiach odnotowano silną wichurę. Dane pogodowe wskazują na wystąpienie zjawiska na obszarze, gdzie potencjalnie występują poszukiwane gatunki drewna.
- **Przypadek trudny:** W Oregonie szaleją pożary lasów, przez co zintensyfikowano wycinkę drzew na zagrożonych obszarach, gdzie potencjalnie występuje klon wielkolistny.
- **Wzorcowy wynik i gdzie trafia:** Huragan kategorii 4. na terenie Hondurasu, Belize i Gwatemali. Przewidywane duże uszkodzenia drzewostanu. Możliwość pozyskania: Mahoń honduraski, Ziricote.
- **Źródło i wolumen danych** *(Status: brak zakreślenia)*: Otwarte i płatne serwisy pogodowe z dostępnym API, ok. 1000–1500 rocznie.
- **Czego brakuje albo co może unieważnić wnioski:** Niepełna dokładność geograficzna zdarzeń, nieaktualne mapy występowania gatunków, brak potwierdzenia rzeczywistych uszkodzeń.

---

## B. Sukces i porażka

### B1. Sukces *(→ KANWA 6 · Status: brak zakreślenia)*

W ciągu 24 miesięcy od uruchomienia asystenta AI dział Supply Chain zwiększa wolumen pozyskiwanego drewna poszukiwanych gatunków, mierzony w m³ surowca zakupionego dzięki rekomendacjom systemu, bez pogorszenia terminowości zaopatrzenia, rentowności zakupów oraz zgodności z przepisami dotyczącymi pozyskiwania drewna.

### B2. Porażki *(→ KANWA 5)*

1. **Dotyka osoby ponoszącej skutek błędu:** Błędne rekomendacje powodują stratę czasu pracowników Supply Chain. *(Uwaga w warstwie tekstowej karty: „Koszt: średnio 6 godzin pracy na każdy przypadek false-positive”.)*
2. **System działa, a wartości nie ma:** Prawidłowo wykrywane zdarzenia nie przekładają się na rzeczywiste zakupy.
3. **Dowolna:** Pominięcie istotnego zdarzenia skutkuje utratą możliwości pozyskania cennego surowca. *(trudno sprawdzalne)*

### B3. Błąd, który zmienia warunki `[MINIMUM]` *(→ KANWA 5 · Status: brak zakreślenia)*

Nie przewidujemy takiego błędu, że jeden spowoduje interwencyjne zatrzymanie systemu. Przewidziano niski poziom autonomii narzędzia (asystenta) pełniącego funkcję pomocniczą, tj. przegląd i wstępna weryfikacja [A5, pkt. 1,2]. Inne kroki generujące kosztowne ryzyka dalej pozostają pod kontrolą człowieka [A5, pkt. 3,4].

---

## Pytania od innej grupy (Zjazd 1)

| # | Pytanie | Nasza odpowiedź albo czego jeszcze nie wiemy | Status |
|---|---|---|---|
| 1 | Skąd wiemy to, że średnio 6 godzin pracy na każdy przypadek false-positive? | Z analizy czasu pracy. | brak zakreślenia |
| 2 | Skąd wiemy to, że poprawi się ilość pozyskiwanych materiałów? | Nie wiemy, ale zakładamy, jako że zwiększy się liczba leadów i pracownicy SC skupią się na ich praktycznej weryfikacji. | brak zakreślenia |

---

## Wkład osobisty (Zjazd 1)

| Imię | Twierdzenie (pole) | Jak sprawdzone albo jak sprawdzić, źródło | Status po |
|---|---|---|---|
| Dmytro Demidenko | Wdrożenie AI będzie tańsze od Alternatywy (Kanwa 7) | Sprawdzenie kosztów wynajęcia agencji na miejscu pozyskania | brak zakreślenia |
| Adam Grochowalski | Nieaktualne mapy występowania gatunków (A7) | Propozycja: ustalenie źródła i daty map, z których korzysta dziś SC, i porównanie z 5 ostatnimi zakupami | **`Z`** |
| Witold Michalak | Źródło i wolumen danych (B2.3) | Jeżeli przypadek B2.3 zostanie odkryty „po fakcie”, zaewidencjonowanie, z jakiego źródła pozyskano informację i uzupełnienie integracji | brak zakreślenia |
| Marcin Rutkowski | AI obniży koszt pozyskania 1 m³ drewna (Kanwa 9 / A2) | Sprawdzenie dostępności, aktualności i dokładności geograficznej źródeł oraz przetestowanie ich integracji na historycznych zdarzeniach naturalnych | brak zakreślenia |
