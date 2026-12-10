# ASAI-EVAL05 · AI System Assurance Card — Zjazd 2

**Źródło:** PDF *AI System Assurance Card — Zjazd 2* (ASAI-EVAL05)
**Numer grupy:** 1 · **Data aktualizacji:** 2026-12-05

> **Oznaczenia statusu:** `Z` = założenie · `CD` = częściowy dowód · `D` = dowód. Statusy poniżej wiernie odzwierciedlają zakreślenia w karcie ze Zjazdu 2.

---

## C. Profil jakości i metryki

### C1. Atrybuty jakości istotne dla tego procesu `[MINIMUM]`

| Atrybut jakości (NIST AI RMF / opis procesowy) | Dlaczego jest warunkiem wartości w tym procesie | Status |
|---|---|---|
| **Poprawność i niezawodność** — *Trafność wskazania regionu i gatunku drewna na podstawie zdarzenia naturalnego* | System musi prawidłowo identyfikować zdarzenia naturalne i korelować je z obszarami występowania poszukiwanych gatunków drzew. | **`Z`** |
| **Wyjaśnialność** — *Zrozumiałość powodu, dla którego wskazano daną okazję zakupową* | Pracownik Supply Chain musi rozumieć, dlaczego system wskazał dany region i gatunek drewna jako potencjalną okazję zakupową. | **`Z`** |
| **Rozliczalność i przejrzystość** — *Możliwość sprawdzenia źródeł każdej rekomendacji* | Każda rekomendacja powinna zawierać źródła danych umożliwiające jej niezależną weryfikację przez pracownika. | **`Z`** |
| **Odporność i ochrona** — *Stabilne działanie przy brakach i zmianach w danych źródłowych* | System musi odpowiednio reagować na niedostępność źródeł, niekompletność danych oraz zmiany formatów dostarczanych informacji. | **`Z`** |
| **Bezpieczeństwo** — *Rzetelne pokazywanie niepewności i ryzyk związanych z pozyskaniem surowca* | System nie może przedstawiać potencjalnych możliwości zakupowych jako potwierdzonych ani pomijać znanych zagrożeń związanych z pozyskaniem surowca. | **`Z`** |

### C2. Atrybuty świadomie pominięte

- **Ochrona prywatności** – podstawowa funkcjonalność systemu opiera się na danych środowiskowych i geograficznych, bez konieczności przetwarzania danych osobowych.
- **Sprawiedliwość** – system nie ocenia osób ani grup społecznych, lecz identyfikuje potencjalne możliwości pozyskania surowca na podstawie danych o zdarzeniach naturalnych.

---

### C3. Specyfikacja kluczowych metryk

#### Krok 1. Rdzeń metryki `[MINIMUM]`

| M | Nazwa | Co liczymy: ile z ilu | Ile jest dziś | Status | Próg: przy jakiej wartości reagujemy i co zmieniamy |
|---|---|---|---|---|---|
| **M1** | Przyrost wolumenu pozyskiwanego drewna | Procentowa zmiana wolumenu zakupionego drewna względem porównywalnego okresu przed wdrożeniem AI. | Brak ustalonej wartości bazowej. Do pozyskania z systemu zakupowego. | **`Z`** | Brak wzrostu po 12 miesiącach – przegląd i modyfikacja zakresu monitorowanych regionów oraz gatunków drewna. |
| **M2** | Jednostkowy koszt pozyskania drewna `[PLN/m³]` | Całkowity koszt pozyskania drewna, wraz z kosztami AI i pracy Supply Chain, podzielony przez wolumen zakupionego surowca. | Do ustalenia na podstawie danych finansowych i zakupowych. | **`Z`** | Wzrost kosztu jednostkowego względem wartości bazowej – analiza kosztów i ograniczenie zakresu działania asystenta w nierentownych obszarach. |
| **M3** | Nakład pracy człowieka `[h/lead]` | Liczba roboczogodzin pracowników poświęconych na monitoring źródeł, analizę danych i identyfikację możliwości zakupowych, podzielona przez liczbę wygenerowanych leadów. | Do ustalenia na podstawie ewidencji czasu pracy Supply Chain. | **`Z`** | Brak redukcji nakładu pracy po 3 miesiącach – przegląd zakresu automatyzacji i czynności nadal wykonywanych ręcznie. |
| **M4** | Konwersja leadów `[%]` | Liczba zweryfikowanych leadów AI zakończonych zakupem drewna podzielona przez liczbę wszystkich zweryfikowanych leadów AI × 100%. | Brak pomiaru. Konieczna analiza historycznych leadów i powiązanych transakcji zakupowych. | **`Z`** | Konwersja leadów AI niższa niż konwersja leadów generowanych ręcznie – rewizja kryteriów generowania leadów. |
| **M5** | Wyprzedzenie czasowe identyfikacji możliwości zakupowej `[h]` | Średnia różnica pomiędzy czasem wystąpienia zdarzenia naturalnego w monitorowanym regionie a czasem wygenerowania powiązanego leada. Wartość dodatnia oznacza identyfikację przed zdarzeniem, ujemna – po zdarzeniu. | Brak pomiaru. Konieczna rejestracja czasu wystąpienia zdarzenia i utworzenia leada w procesie AS-IS. | **`Z`** | Brak skrócenia czasu identyfikacji po 6 miesiącach – zwiększenie częstotliwości monitorowania źródeł lub zmiana sposobu ich przetwarzania. |

#### Krok 2. Prowadzenie pomiaru

| M | Cel | Horyzont: do kiedy | Metoda pomiaru: skąd dane, jak często | Właściciel pomiaru | Priorytet |
|---|---|---|---|---|---|
| **M1** | Zwiększenie wolumenu pozyskiwanego drewna | 24 miesiące | Dane zakupowe z ERP oraz rejestr leadów powiązanych z transakcjami zakupowymi. Pomiar kwartalny. | Dyrektor ds. zaopatrzenia | Krytyczna |
| **M2** | Utrzymanie jednostkowego kosztu pozyskania drewna | 24 miesiące | Dane finansowe, zakupowe i koszty operacyjne; kwartalnie | Kontroler finansowy | Krytyczna |
| **M3** | Redukcja nakładu pracy człowieka na generowanie jednego leada | 3 miesiące | Ewidencja czasu pracy przypisanego do leadów; miesięcznie | Kierownik Supply Chain | Ważna |
| **M4** | Utrzymanie lub zwiększenie konwersji leadów | 12 miesięcy | Rejestr leadów, wyniki ich weryfikacji oraz powiązane transakcje zakupowe w ERP. Pomiar kwartalny. | Kierownik Supply Chain | Ważna |
| **M5** | Zwiększenie średniego wyprzedzenia czasowego identyfikacji możliwości zakupowych względem procesu AS-IS | 6 miesięcy | Rejestr leadów oraz historyczne dane meteorologiczne i raporty o zdarzeniach naturalnych. Pomiar miesięczny. | Kierownik Supply Chain | Ważna |

---

### C4. Kompromisy: co poświęcamy

Zbyt wczesne generowanie leadów (poprawa M5) zwiększa niepewność prognoz, co może skutkować pogorszeniem konwersji leadów (M4). Z kolei zbyt niskie progi kwalifikacji zdarzeń mogą prowadzić do przeciążenia zespołu weryfikującego i wzrostu jednostkowego kosztu pozyskania drewna (M2).

Priorytetem jest wczesna identyfikacja najbardziej obiecujących możliwości zakupowych, a nie maksymalizacja liczby generowanych leadów. Akceptujemy ryzyko pominięcia mniej obiecujących możliwości na rzecz utrzymania jakości rekomendacji i dostosowania ich liczby do przepustowości zespołu Supply Chain. Progi kwalifikacji oraz priorytetyzacji leadów będą dostosowywane na podstawie wyników pomiarów.

### Na kanwę · Skrót sekcji C · 6 Metryki *(Status: **`Z`**)*

Wzrost wolumenu pozyskiwanego drewna o minimum 20% bez wzrostu jednostkowego kosztu pozyskania w ciągu 24 miesięcy. Redukcja nakładu pracy na generowanie leada o minimum 80% w ciągu 3 miesięcy, utrzymanie lub poprawa konwersji leadów w ciągu 12 miesięcy oraz zwiększenie wyprzedzenia czasowego identyfikacji możliwości zakupowej o minimum 48 h w ciągu 6 miesięcy (dziś brak pomiarów bazowych dla wszystkich pięciu metryk).

---

## Pytania od innej grupy (Zjazd 2)

| # | Pytanie | Nasza odpowiedź albo czego jeszcze nie wiemy | Status |
|---|---|---|---|
| 1 | Jaki okres przed wdrożeniem AI uznajecie za bazowy: wprost ostatnie 12 miesięcy, czy te same kwartały z ostatnich 4 lat? | Wybór tych samych kwartałów z ostatnich czterech lat jest uzasadniony ze względu na sezonowość oraz dużą zmienność częstotliwości i intensywności występowania zdarzeń naturalnych w poszczególnych latach. Wartość referencyjna: średnia per kwartał. | brak zakreślenia |
| 2 | Czy wszystkie dane pozyskania surowca w ERP są w tej samej jednostce miary, czy trzeba je przeliczać? | Wolumen pozyskanego drewna w systemie ERP jest zawsze wyrażony w metrach sześciennych (m³), dlatego nie ma konieczności przeliczania jednostek miary. | brak zakreślenia |

---

## Wkład osobisty (Zjazd 2)

| Osoba | Twierdzenie (pole) | Jak sprawdzone albo jak sprawdzić, źródło | Status po |
|---|---|---|---|
| Witek Michalak | Przyrost wolumenu pozyskiwanego drewna | Zadanie dla analityka danych, pod kontrolą dyrektora ds. zakupów. Weryfikacja załączników i raportów do faktur zakupu, jednostek miar oraz analiza opóźnienia pomiędzy fakturowaniem a realną dostępnością surowca w magazynie. | **`Z`** |
| Adam Grochowalski | M2 – dzisiejszy koszt jednostkowy pozyskania drewna `[PLN/m³]` | Suma kosztów zakupu, transportu i pracy SC z ostatnich 4 kwartałów (dane finansowe) / wolumen m³ z ERP. Podział na region i gatunek. Właściciel: kontroler finansowy. Brak kosztów pracy SC: ustalić stawkę z finansów. | **`Z`** |
| Dmytro Demidenko | M3 – wartość bazowa nakładu pracy człowieka na identyfikację jednej możliwości zakupowej `[h/lead]` | Wartość bazową ustalimy na podstawie ewidencji czasu pracy Supply Chain i rejestru leadów. W przypadku braku danych przeprowadzimy dwutygodniowy pomiar czasu monitorowania źródeł, analizy danych i generowania leadów. Odpowiedzialny: kierownik Supply Chain. | **`Z`** |
| Marcin Rutkowski | C3, M5 – brak wartości bazowej wyprzedzenia czasowego identyfikacji możliwości zakupowej w procesie AS-IS | Zestawienie historycznych danych meteorologicznych określających moment wystąpienia zdarzenia naturalnego z datą i godziną identyfikacji powiązanej możliwości zakupowej przez pracownika Supply Chain. Jeżeli dane historyczne są niedostępne, należy rozpocząć ewidencjonowanie tych informacji w obecnym procesie. Za pomiar odpowiada kierownik Supply Chain. | **`Z`** |
