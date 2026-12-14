# Fatura Defteri (Energy Ledger) — aylık fatura takibi

[English guide](README.md)

Elektrik, doğal gaz ve su faturalarınızı Home Assistant içinde aylık olarak kaydedin; tüketimi ve tutarı Enerji panosunda görün. Banka veya bulut hesabı ya da akıllı sayaç gerekmez.

0.7.0 sürümünden bu yana faturaları Home Assistant'ın kendi formlarında ekleyebilir, düzenleyebilir ve silebilir; çok sayıda faturayı Excel'den veya metinden aktarabilir ve son Excel aktarımını geri alabilirsiniz. Grafikler HA'nın yerleşik **Enerji** panosundadır; ayrı bir yan menü paneli yoktur. Bu bir **özel entegrasyondur**, resmi Home Assistant uygulaması değildir.

## Hızlı başlangıç

1. **HACS**'ta sağ üstteki **⋮** menüsünden **Özel depolar**'ı açın, `https://github.com/trkenankement/ha-energy-ledger` adresini yazın, **Tür: Integration** seçip ekleyin.
2. HACS'ta **Energy Ledger**'ı açın ve **İndir**'e basın.
3. Home Assistant'ı yeniden başlatın.
4. **Ayarlar → Cihazlar ve hizmetler → Entegrasyon ekle** ile **Energy Ledger**'ı arayıp açın (kurulduktan sonra Türkçe arayüzde «Fatura Defteri» adıyla görünür) ve faturalarınızdaki para birimini seçin.
5. **Fatura Defteri → Yapılandır → Fatura ekle** (veya **Excel dosyasından aktar**) ile faturalarınızı girin; ardından [Sonuçları görme](#4-sonuçları-görme) bölümündeki gibi Enerji panosuna bağlayın.

Gereksinimler: Home Assistant 2026.10 veya üzeri, etkin Recorder ve tam saatlik UTC farkı kullanan bir saat dilimi. Kurmadan veya güncellemeden önce tam yedek alın.

## 1. Neleri kaydeder?

| Tür | Tüketim birimi | Tutar |
| --- | --- | --- |
| Elektrik | kWh | Seçilen para birimi |
| Doğal gaz | Faturadaki m³ veya kWh | Seçilen para birimi |
| Su | m³ | Seçilen para birimi |

Her tür ve fatura dönemi için tek kayıt tutulur. Aynı tür ve dönemi yeniden girmek eski faturanın yerini alır; iki kez toplanmaz. Özet sensörler kaydedilen toplamları birime göre gösterir; geçmiş tüketim ve tutarlar ayrıca Recorder istatistiklerine yazılır.

Doğal gaz faturanızda hem Sm³ hem kWh yazar; tutar kWh üzerinden hesaplanır. Bir birim seçin ve tüm aylarda aynısını kullanın (öneri: kWh). Doğal gazın m³ ve kWh değerleri birbirine dönüştürülmez ve toplanmaz. Birimi değiştiren bir düzeltme eski faturanın ve tutarının yerini alır. Eksik fatura sıfır tüketim demek değildir.

## 2. Kurulum

TRY, EUR, USD ve GBP desteklenir. Para birimi kurulumda sabitlenir; saat dilimi Home Assistant ayarını izler. Entegrasyon ek Python paketi kurmaz; Home Assistant'ın sağladığı kütüphaneleri kullanır.

### HACS özel deposu

Depo herkese açıktır, ancak HACS'ın varsayılan kataloğunda değildir; [Hızlı başlangıç](#hızlı-başlangıç) adımlarını izleyin. Kurulum GitHub'dan kod indirir, faturalarınızı göndermez. Güncellemeleri HACS önerir; kendiliğinden `git pull` yapılmaz.

### Manuel kurulum

1. [ha-energy-ledger](https://github.com/trkenankement/ha-energy-ledger) deposundan kaynak dosyalarını indirin.
2. `custom_components/energy_ledger` klasörünü yapısını koruyarak `/config/custom_components/` içine kopyalayın.
3. Home Assistant'ı yeniden başlatın.
4. **Ayarlar → Cihazlar ve hizmetler → Entegrasyon ekle** ile **Energy Ledger**'ı arayıp açın ve para birimini seçin (kurulduktan sonra Türkçe arayüzde «Fatura Defteri» adıyla görünür).

## 3. Fatura ekleme, düzeltme ve aktarma

### Fatura ekleme

1. **Ayarlar → Cihazlar ve hizmetler → Fatura Defteri → Yapılandır → Fatura ekle** yolunu izleyin.
2. Türü (doğal gazda faturadaki birimi) ve **fatura dönemini (tüketim ayı)** `YYYY-AA` biçiminde seçin, örneğin `2026-01`. Form bir önceki ayı önerir.
3. Tüketimi ve bu döneme ait **fatura tutarını (KDV dahil)** yazın. Önceki dönem borcunu ve gecikme zammını eklemeyin. Ondalık virgül veya nokta kullanabilirsiniz; binlik ayırıcı ve para birimi yazmayın. Değerler 0–1.000.000.000 arasında ve en fazla altı ondalık basamaklı olmalıdır.
4. Yeni ve önceki değerleri inceleyip onaylayın. Onaylamadan formu kapatırsanız hiçbir şey kaydedilmez.

Faturadaki dönemi veya son okuma ayını girin; son ödeme tarihini değil. İki aya yayılan bir faturanın dönemini siz seçersiniz; entegrasyon orantılı dağıtım yapmaz. Bu ay ve önceki 119 ay girilebilir.

Düzeltmek için **Faturayı düzenle**'yi seçin, faturayı listeden (en yenisi üstte) seçin, dolu gelen değerleri değiştirip önizlemeyi onaylayın. Silmek için **Fatura sil**'i seçin, faturayı aynı listeden seçip onaylayın. Yalnız Fatura Defteri istatistikleri yeniden hesaplanır; diğer entegrasyonların geçmişi değişmez. Eski istatistiklerin üzerine yazılabilmesi için yerelde sıfır değerli bir silme işareti kalır. Bu, Recorder geçmişinden veya yedeklerden güvenli silme değildir.

Fatura önce kaydedilir. İstatistikler ardından arka planda tüm defterden yeniden oluşturulur; böylece eski saatlik toplamlar ve önceki başlangıç noktaları kaldırılır. Recorder meşgulse veya hata verirse kaydedilen fatura korunur ve yeniden oluşturma sonraki saatlik kontrolde ya da yeniden başlatmada tekrar denenir. "Kayıt işlemi doğrulanamadı" iletisi yalnız fatura dosyasına yazmada gerçek bir sorun olduğunda gösterilir.

### Excel dosyasından aktarma

[Excel şablonunu](examples/fatura-sablonu.xlsx) indirin. İlk sayfayı (**Faturalar**) doldurun; ikinci sayfa (**Nasıl doldurulur**) kuralları iki örnekle açıklar ve hiçbir zaman aktarılmaz. Ardından Yapılandır menüsünde **Excel dosyasından aktar**'ı seçin.

- Yalnız ilk görünür sayfanın A–E sütunları okunur. F ve sonraki sütunlardaki notlar, formüller veya diğer değerler yok sayılır.
- A–E içinde formül, DOĞRU/YANLIŞ ve hata değerleri kabul edilmez. Dosyayı makro, dış çalışma kitabı bağlantısı, OLE nesnesi veya veri bağlantısı olmadan `.xlsx` olarak kaydedin. Hücre köprüleri (hyperlink) kabul edilir ve hiçbir zaman açılmaz.
- Sayı hücrelerindeki değerler Excel'in gösterdiği gibi 15 anlamlı basamağa ve altı ondalığa yuvarlanır; önizleme yuvarlanmış değeri gösterir. Metin olarak yazılan sayılar yukarıdaki katı biçime uymalıdır.
- En fazla 360 fatura ve 2 MiB dosya kabul edilir.
- Bir hücre okunamazsa ileti satırı, sütunu ve nedeni söyler; örneğin "7. satırdaki **Tutar (E)** hücresi okunamadı". Siz onaylamadan hiçbir şey kaydedilmez.

Kabul edilen adlar (büyük/küçük harf fark etmez; Excel'de ve metinde aynı):

| Alan | Kabul edilen başlıklar | Kabul edilen değerler |
| --- | --- | --- |
| Tür | `Tür`, `Fatura türü`, `kind` | `Elektrik`, `electricity`; `Doğal Gaz`, `Doğalgaz`, `dogalgaz`, `dogal gaz`, `gas`, `natural gas`; `Su`, `water` |
| Dönem | `Dönem`, `Ay`, `month`, `period` | `2026-01`, `2026/01`, `01.2026`; Excel'de tarih hücresi de olur |
| Birim | `Birim`, `Tüketim birimi`, `unit` | `kWh`; `m³`, `m3`, `Sm³`, `Sm3` (hepsi m³ olarak saklanır) |
| Tüketim | `Tüketim`, `consumption` | `224,67` gibi bir sayı |
| Tutar | `Tutar`, `Tutar (TL)`, `Tutar (₺)`, `cost`, `amount` | `1850,40` gibi bir sayı |

Sütunların sırası serbesttir. Onaylamadan önce eski ve yeni değerleri inceleyin; aktarımda olmayan faturalar değişmez. Bir aktarımda doğal gaz hem m³ hem kWh ile girilmişse önizleme uyarır.

**Son Excel aktarımını geri al**, defteri değiştiren son Excel aktarımını önizleyip geri alır. Önceki değerleri geri getirir ve yeni eklenen faturaları, sonradan düzenlenmedikleri sürece kaldırır. Yeniden başlatmadan sonra da çalışır; metinden aktarım için geçerli değildir. Yalnız bir geri alma adımı, aynı özel defter dosyasında saklanır. 0.6.1'den önceki aktarımlar bu menüden geri alınamaz.

### Metinden toplu aktarma

**Metinden toplu aktar**'ı seçin ve noktalı virgülle ayrılmış satırları yapıştırın. İlk satır, yukarıdaki adlarla yazılmış başlıktır; örneğin `Tür;Dönem;Birim;Tüketim;Tutar` veya `kind;month;unit;consumption;cost`. Tutarlar kurulumda seçilen para birimindedir.

Kaydetmeden önce tüm satırlar doğrulanır; aynı aktarımda aynı tür ve dönem iki kez yazılamaz ve hatalar satır numarasını söyler. Mevcut tür ve dönem değiştirilir; aktarımda olmayan aylar korunur. En fazla 360 satır ve 65.536 karakter kabul edilir.

## 4. Sonuçları görme

Faturayı kaydettikten sonra Recorder kuyruğunun işlenmesini bekleyin. **Ayarlar → Kontrol panelleri → Enerji** içinde her kaynak için şu istatistikleri seçin:

| Tür | Tüketim istatistiği | Tutar istatistiği |
| --- | --- | --- |
| Elektrik | `energy_ledger:electricity_consumption` | `energy_ledger:electricity_cost` |
| Doğal gaz (m³) | `energy_ledger:gas_consumption` | `energy_ledger:gas_cost` |
| Doğal gaz (kWh) | `energy_ledger:gas_consumption_kwh` | `energy_ledger:gas_cost` |
| Su | `energy_ledger:water_consumption` | `energy_ledger:water_cost` |

Entegrasyonun yayımladığı yedi dış istatistik bunlardır. `energy_ledger:gas_consumption_kwh`, kWh ile girilmiş bir doğal gaz faturası kaydedildikten sonra görünür. Enerji panosu doğal gazda aynı anda tek birim kullanır: faturalarınıza uyan gaz istatistiğini seçin ve ortak gaz tutarını yalnız bir kez bağlayın. Özet sensörleri değil, bu istatistikleri seçin.

**Görünümü Ay veya Yıl yapın.** Aylık faturanın tamamı ayın ilk saatine yazılır; günlük ve saatlik grafiklerdeki sıçrama gerçek günlük kullanım değil, muhasebe kaydıdır. Uydurma bir günlük dağılım oluşturulmaz.

Basit bir aylık grafik için herhangi bir panoya **İstatistik grafiği** kartı ekleyin (**Panoyu düzenle → Kart ekle → Manuel**) ve şunu yapıştırın:

```yaml
type: statistics-graph
title: Aylık fatura tutarları
period: month
chart_type: bar
days_to_show: 365
stat_types:
  - change
entities:
  - energy_ledger:electricity_cost
  - energy_ledger:gas_cost
  - energy_ledger:water_cost
```

Tüketim için aynı ayarlarla ikinci bir kart ekleyin:

```yaml
type: statistics-graph
title: Aylık tüketim
period: month
chart_type: bar
days_to_show: 365
stat_types:
  - change
entities:
  - energy_ledger:electricity_consumption
  - energy_ledger:gas_consumption_kwh
  - energy_ledger:gas_consumption
  - energy_ledger:water_consumption
```

Elektrik faturası evin şebeke toplamıdır; akıllı prizler cihaz kırılımıdır. Aynı tüketimi hem ölçüm hem fatura olarak iki şebeke kaynağına eklemek çift sayım yapar.

Yedi özet sensör tek bir **Fatura Defteri** hizmet cihazı altında toplanır; örneğin "Elektrik tüketimi (tüm kayıtlar)" ve "Doğal gaz tüketimi (kWh)".

<!-- Eklenecek ekran görüntüleri (bu depoda üretilemiyor):
- [ ] Fatura ekle, Düzenle, Sil, Excel ve Geri al seçenekleriyle Yapılandır menüsü
- [ ] Dönem ve tutar açıklamalarıyla Fatura ekle formu
- [ ] Karışık doğal gaz birimi uyarısıyla Excel aktarım önizlemesi
- [ ] Satır ve sütun belirten bir aktarım hatası
- [ ] Ay görünümünde Enerji panosu
- [ ] Yukarıdaki istatistik grafiği kartları
-->

## 5. Mahremiyet ve erişim

Faturalarınız yalnız bu Home Assistant'ta saklanır, bu entegrasyon tarafından internete gönderilmez. Entegrasyonda bulut istemcisi, telemetri veya dış ağ bağlantısı kodu yoktur. Kayıtlar `.storage` içindeki defter dosyasında, Recorder istatistiklerinde ve yedeklerde bulunur. Özet sensörler toplamları, fatura sayısını ve son dönemi gösterir; tam fatura satırlarını göstermez. Kurulum araçları ve diğer entegrasyonlar internete çıkabilir; bu entegrasyon bir güvenlik duvarı değildir. Bu bir kaynak kodu kontrolüdür, canlı paket yakalama değildir.

Excel dosyası HA'nın kimlik doğrulamalı yükleme noktasıyla HA sunucusuna gönderilir ve orada işlenir; dışarıda bir dönüştürme servisi yoktur. İşlenen geçici dosyayı HA temizler. HA'ya uzaktan bir bulut bağlantısıyla erişiyorsanız yükleme o bağlantıdan geçer.

Yerel saklama, yalnız yöneticinin görebildiği veya şifrelenmiş saklama anlamına **gelmez**. Durumları okuyabilen diğer HA kullanıcıları ve istemcileri toplamları, fatura sayılarını ve son dönemleri görebilir. 0.2.x ile oluşmuş Recorder geçmişi ve eski yedekler tam fatura özelliklerini hâlâ içerebilir. Yapılandırma formları HA'nın yönetici yetkilerine dayanır. Defter dosyası HA'nın özel dosya moduyla yazılır; bu Recorder'ı, önceki yedekleri ve HA'daki okuma yetkilerini değiştirmez. HA erişimini, dosyaları ve yedekleri koruyun; gerçek faturaları, `.storage` klasörünü, parolaları veya yedek arşivlerini yayımlamayın.

Entegrasyonu kaldırmak kayıtları ve Recorder geçmişini kendiliğinden silmez. Yeniden eklerseniz yeni ve boş defter bu geçmişi korur; Ayarlar > Onarımlar önceki kurulumun faturalarını almayı önerir.

## 6. Sınırlar ve sorun giderme

- Tek hane ve tür başına tek aylık kayıt desteklenir. Çoklu sayaç, tarife hesabı, döviz dönüşümü ve PDF okuma yoktur.
- Para birimi değişikliği geçmiş kayıtları yeniden değerlemez. Home Assistant'ın saat dilimi değişirse faturalar aylarını korur ve istatistikler yeni saat diliminin ay başlarına göre yeniden oluşturulur. Tam saatlik olmayan saat dilimleri reddedilir; defter o zaman önceki saat dilimini kullanmaya devam eder.
- İstatistikler başlangıç, her fatura ayı ve son tamamlanan saat için seyrek kümülatif noktalar kullanır.
- Tek aktarım en fazla 360 satırdır. Kayan 120 aylık giriş penceresinin eski geçerli kayıtları düşürmemesi için defterin ayrıca 10.000 kayıtlık bir güvenlik sınırı vardır.
- Boş defterdeki sıfır toplam evin hiç tüketmediğini göstermez.
- Fatura dosyası okunabiliyor ama içeriği tanınmıyorsa kurulum durur ve **Ayarlar → Onarımlar** dosyanın değiştirilmediğini açıklar; entegrasyon bu dosyanın üzerine boş bir defter yazmaz. Dosya JSON olarak hiç okunamıyorsa Home Assistant onu kendisi `.corrupt.<zaman>` uzantısıyla yeniden adlandırır ve defter boş açılır; faturalarınız o dosyada kalır. Her iki durumda da dosyayı sorundan önce alınmış bir yedekten geri yükleyin.
- İstatistikler görünmüyorsa faturanın onaylandığını ve Recorder'ın çalıştığını kontrol edin; HA günlüğünde `energy_ledger` arayın. Başarısız bir yeniden oluşturma her saat yeniden denenir. Sorun ararken çalışan diğer Enerji kaynaklarını değiştirmeyin.

## 7. Yükseltme notları

HACS ile veya bileşen dosyalarını değiştirerek güncelleyin, ardından HA'yı yeniden başlatıp fatura sayısını ve aylık/yıllık toplamları kontrol edin. Güncellemek için entegrasyonu kaldırıp yeniden eklemeyin. Geri dönmek için güncelleme öncesi yedeği geri yükleyin.

- Kararlı `energy_ledger.<config-entry-id>` saklama anahtarı güncellemelerde korunur.
- 0.5.1 defterin tamamını doğrular ve Store `1.1`, `1.2` veya `1.3` verisini HA'nın özel, atomik dosya yazımıyla `2.1` biçimine taşır. Eski doğal gaz faturalarının m³ birimi ve miktarı korunur; faturaları yeniden girmeniz gerekmez. Eski sürümler Store 2.1 dosyasını okuyamaz ve sonradan eklenen kWh faturalarını yanlış yorumlamamalıdır.
- 0.4.2, Store `1.1` ve `1.2` verisini `1.3` biçimine taşıdı.
- 0.4.1, istatistik projeksiyonunu sürüm 3'e yükseltti; HA açıldıktan sonra 0.3.x/0.4.0 geçmişi dahil yalnız Fatura Defteri istatistiklerini yeniden kurar. Fatura kayıtları ve diğer istatistikler korunur.
- 0.6.0, ayrı yan menü panelini faturaları ve Enerji kaynaklarını değiştirmeden kaldırdı.
- 0.7.0: özet sensörler tek cihaz altında çevrilmiş adlar aldı. Benzersiz kimlikleri değişmediği için mevcut varlık kimlikleri ve geçmiş korunur.

## 8. Test ve geliştirme

Depo kökünde sentetik birim ve kontrat testlerini çalıştırın:

```sh
python -m unittest discover -s tests -v
```

Testler düzeltme, tekrar giriş, silme, bağımsız aylık toplamlar, hatalı girdiler, seyrek uzun geçmiş, tamamlanmamış saat, saat dilimi penceresi, saklanan kayıt bütünlüğü, çeviriler, aktarım sınırları ve Excel şablonunu kapsar. Yönetici testleri gerçek sınıfları yalıtılmış Store ve SQLite Recorder test nesneleriyle çalıştırır: eski saatlik noktalar, geçmiş aya aktarım, projeksiyon geçişi, eşzamanlı düzeltmeler, yeniden başlatma kurtarması, Store yazma ve Recorder hataları ile arka planda yeniden oluşturma. Bunlar canlı Home Assistant kabulü veya stres testi değildir. Kaynak kodundaki ağ sınırı testi paket yakalama değildir.

`tests_ha/` içindeki duman testleri entegrasyonu bellekte çalışan bir Recorder ile gerçek bir Home Assistant 2026.10.0 içinde kurar, Yapılandır menüsünden bir fatura kaydeder ve kaldırır. `pytest-homeassistant-custom-component` (Python 3.14) gerektirir ve CI'da çalışır:

```sh
pip install pytest-homeassistant-custom-component==0.13.371
cd tests_ha && python -m pytest -v
```

GitHub Actions her gönderimde Home Assistant'ın `hassfest` denetimini ve HACS doğrulamasını da çalıştırır; iki eylem de belirli bir commit'e sabitlenmiştir.

`tools/build_brand.ps1` marka simgelerini yeniden üretir ve yalnız Windows'ta çalışır (System.Drawing kullanır).
