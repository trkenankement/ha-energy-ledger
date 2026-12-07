# Energy Ledger — aylık fatura takibi

[English guide](README.md)

Elektrik, doğalgaz ve su faturalarının aylık tüketimini ve tutarını Home Assistant içinde kaydedin; ardından Enerji ekranında tüketim ve maliyet olarak görüntüleyin. Banka/bulut hesabı veya akıllı sayaç gerekmez.

Faturaları **Ayarlar → Cihazlar ve hizmetler → Fatura Defteri (Energy Ledger) → Yapılandır** üzerinden ekleyin, düzeltin veya Excel’den aktarın. Grafikler yalnız HA’nın yerleşik **Enerji** ekranındadır; ayrı yan menü paneli yoktur.

Bu bir **özel entegrasyondur**, resmi Home Assistant uygulaması değildir. 0.6.0, mevcut kayıtları ve Enerji kaynaklarını değiştirmeden ayrı paneli kaldırır.

## 1. Neleri kaydeder?

| Kaynak | Tüketim birimi | Maliyet |
| --- | --- | --- |
| Elektrik | kWh | Seçilen para birimi |
| Doğal gaz | Faturadaki m³ veya kWh | Seçilen para birimi |
| Su | m³ | Seçilen para birimi |

Her kaynak ve muhasebe ayı için tek kayıt tutulur. Aynı ayı tekrar girmek eski kaydı değiştirir; iki kez toplamaz. Özet varlıklar kaydedilmiş toplamları birime göre gösterir; geçmiş tüketim ve maliyet ayrıca Recorder istatistiklerine yazılır.

Faturada birimini doğruladığınız tüketimi girin. Doğal gazın m³ ve kWh değerleri dönüştürülmez veya toplanmaz. Birim düzeltmesi eski faturanın ve maliyetinin yerini alır. Eksik fatura, sıfır tüketim demek değildir.

## 2. Kurulum

HA 2026.10 veya üzeri, etkin Recorder ve tam saat UTC ofsetli saat dilimi gerekir. Para birimi ve saat dilimi ilk kurulumda sabitlenir. TRY, EUR, USD ve GBP desteklenir. Entegrasyon ek pip paketi kurmaz; HA'nın sağladığı kütüphaneleri kullanır.

Önce tam HA yedeği alın.

Güncellemede kararlı `energy_ledger.<config-entry-id>` saklama anahtarı korunur. 0.5.1 mevcut defterin tamamını doğrular, Store `1.1`, `1.2` veya `1.3` verisini `2.1` biçimine taşır ve kısıtlı dosya izinleriyle atomik olarak yeniden yazar. Eski doğal gaz faturalarının m³ birimi ve miktarı korunur. Faturaların yeniden girilmesi gerekmez. Güncelleme için entegrasyonu kaldırıp tekrar eklemeyin: bileşen dosyalarını değiştirin, HA'yı yeniden başlatın, kayıt sayısı ile aylık/yıllık toplamları doğrulayın. Geri dönüş için güncelleme öncesi HA yedeğini geri yükleyin. Eski entegrasyon Store 2.1 dosyasını okuyamaz; yeni kWh faturaları eski sürümde m³ olarak açılmamalıdır.

### Manuel kurulum

1. [ha-energy-ledger](https://github.com/trkenankement/ha-energy-ledger) deposundan kaynak dosyalarını indirin.
2. `custom_components/energy_ledger` klasörünü yapısını koruyarak `/config/custom_components/` içine kopyalayın.
3. HA'yı yeniden başlatın.
4. **Ayarlar → Cihazlar ve hizmetler → Entegrasyon ekle → Energy Ledger** yolundan para birimini seçin.

### HACS özel deposu

Depo herkese açıktır; HACS'ın varsayılan kataloğunda değildir. Kurulum yolu **HACS → Özel depolar → depo adresi → Integration → indir → yeniden başlat** şeklindedir. Bu yol v0.2.0 ile doğrulandı. Kurulum GitHub'dan kod indirir, faturalarınızı göndermez. Otomatik `git pull` yapılmaz.

## 3. Fatura ekleme ve düzeltme

1. **Ayarlar → Cihazlar ve hizmetler → Fatura Defteri (Energy Ledger) → Yapılandır → Fatura ekle** yolunu izleyin.
2. Kaynağı (doğal gaz için faturadaki birimi) ve muhasebe ayını `YYYY-MM` biçiminde girin: örneğin `2026-01`.
3. Aylık tüketim ve toplam fatura tutarını yazın. Ondalık virgül veya nokta kullanılabilir; binlik ayırıcı kullanmayın. Değerler 0–1.000.000.000 arasında, en fazla altı ondalık basamaklı olmalıdır.
4. Yeni/eski değerleri inceleyip onaylayın. Onaylamadan formu kapatmak kaydetmez.

Ödeme/vade ayını otomatik olarak tüketim ayı kabul etmeyin. İki aya yayılan fatura için muhasebe ayını sizin seçmeniz gerekir; entegrasyon dönem tahmini veya orantılı dağıtım yapmaz. Bu ay ve önceki 119 ay girilebilir.

Düzeltmek için **Mevcut faturayı düzenle** bölümünden türü ve ayı seçin. Dolu gelen alanlardan yalnız gerekli olanları değiştirip önizlemeyi onaylayın. Silmek için **Fatura sil** menüsünden kaydı seçip onaylayın. Yalnız Energy Ledger istatistikleri yeniden hesaplanır; diğer entegrasyonların geçmişi değiştirilmez. Eski istatistikleri sıfırlamak için yerelde sıfır değerli silme işareti tutulur. Bu işlem Recorder geçmişi veya yedeklerden güvenli veri imhası değildir.

Değişen faturalar önce kalıcı olarak kaydedilir; ardından entegrasyonun kendi istatistikleri temizlenip tüm defterden yeniden oluşturulur. Böylece eski saatlik toplamlar ve önceki başlangıç noktaları kaldırılır. Yarım kalan işlem depoda bekliyor olarak işaretlenir; açılıştan sonra veya sonraki saatlik kontrolde yeniden denenir. Aynı faturanın değişmeden tekrar girilmesi yeniden oluşturmayı tetiklemez.

### Birden fazla faturayı aktarma

Yapılandır menüsünde **Excel dosyası yükle** seçin. İlk görünür sayfada başlıklar **Tür | Dönem | Birim | Tüketim | Tutar** (veya İngilizce `kind | month | unit | consumption | cost`). Kaynak değerleri `electricity`, `gas`, `water`; dönem `YYYY-MM`. Dosya `.xlsx` olmalı; formül, makro veya dış bağlantı kullanmayın. En fazla 360 fatura ve 2 MiB dosya kabul edilir. Aktarılan sayfadaki formüller reddedilir; diğer sayfalar içe alınmaz. Mevcut kayıtların önceki/yeni değerlerini önizleyip onaylayın; aktarımda yer almayan kayıtlar korunur.

[Boş Excel şablonunu](examples/fatura-sablonu.xlsx) indirip ilk sayfayı doldurabilirsiniz. Tür sütunu Elektrik, Doğal Gaz ve Su değerlerini de kabul eder.

**Son Excel aktarımını geri al**, defteri değiştiren son Excel işlemini önizleyip geri alır. Eski değerleri döndürür, yeni eklenen kayıtları kaldırır ve sonradan düzenlenmiş faturaları korur. HA yeniden başlasa da çalışır. Yalnız bir adım saklanır; metinden toplu aktarım ve 0.6.1’den önceki aktarımlar için geçerli değildir.

Alternatif olarak **Metinden toplu aktar** seçip noktalı virgülle ayrılmış satırları yapıştırın. Başlık tam olarak `kind;month;unit;consumption;cost` olmalıdır. `electricity` için `kWh`, `gas` için faturadaki `kWh` veya `m3`/`m³`, `water` için `m3`/`m³` kullanın. Tutarlar kurulumda seçilen para birimindedir. Ondalık virgül kabul edilir.

Onaylamadan önce her satırı inceleyin. Bütün satırlar kayıttan önce doğrulanır; aynı aktarımda tekrarlanan kaynak/ay reddedilir. Mevcut kaynak/ay değiştirilir; aktarımda olmayan aylar korunur. En fazla 360 satır ve 65.536 karakter kabul edilir. Recorder yayını yerel kayıttan sonra yapılır; bu atomik bir veritabanı işlemi değildir ve kesilen yayın açılışta yeniden oluşturulur.

## 4. Enerji ekranına bağlama

Faturayı kaydettikten sonra Recorder kuyruğunun işlenmesini bekleyin. **Ayarlar → Panolar → Enerji** içinde elektrik/gaz/su kaynağını yapılandırırken aşağıdaki istatistikleri seçin:

| Kaynak | Tüketim istatistiği | Maliyet istatistiği |
| --- | --- | --- |
| Elektrik | `energy_ledger:electricity_consumption` | `energy_ledger:electricity_cost` |
| Doğal gaz (m³) | `energy_ledger:gas_consumption` | `energy_ledger:gas_cost` |
| Doğal gaz (kWh) | `energy_ledger:gas_consumption_kwh` | `energy_ledger:gas_cost` |
| Su | `energy_ledger:water_consumption` | `energy_ledger:water_cost` |

Yerleşik Enerji ekranı doğal gaz için aynı anda tek birim türü kullanır. Faturalarınıza uyan gaz istatistiğini seçin ve ortak gaz maliyetini yalnız bir kez bağlayın. m³ ve kWh değerlerini birleştirmeyin. Özet sensörleri değil, yukarıdaki dış istatistikleri seçin. Birimde henüz fatura kaydedilmediyse tüketim istatistiği seçim listesinde görünmeyebilir.

**Aylık veya yıllık görünümü kullanın.** Aylık tüketimin/tutarın tamamı seçilen ayın ilk saatine yazılır. Günlük/saatlik grafikte görülen sıçrama gerçek günlük kullanım değil, muhasebe kaydıdır. Hayali günlük dağılım oluşturulmaz.

Elektrik faturası evin şebeke toplamıdır; akıllı prizler cihaz alt kırılımıdır. Aynı tüketimi hem ölçüm hem fatura olarak iki şebeke kaynağına eklemek çift sayım yapar.

## 5. Mahremiyet ve erişim

Entegrasyonda bulut istemcisi, telemetri veya dış ağ bağlantısı kodu yoktur. Kayıtlar HA'nın `.storage` dosyasında, Recorder istatistiklerinde ve yedeklerinde tutulur. Özet sensörler toplamları, fatura sayısını ve son muhasebe ayını gösterir; tam fatura satırlarını artık yayımlamaz. Kurulum/güncelleme araçları ve diğer HA entegrasyonları internete çıkabilir; bu uygulama güvenlik duvarı değildir. Excel, HA’nın kendi dosya yükleyicisiyle HA’ya gönderilir ve işlenen geçici dosya temizlenir; dışarıda bir dönüştürme servisi yoktur. HA’ya uzaktan bir bulut bağlantısı üzerinden erişirseniz yükleme trafiği o bağlantıdan geçer. Bu bir kaynak kodu kontrolüdür, canlı paket yakalama veya açık bulunmadığına dair garanti değildir.

Yerel saklama, yalnız yöneticinin görebildiği veya bu bileşen tarafından şifrelenen saklama anlamına gelmez. Özet durumlarını okuyabilen HA kullanıcıları/istemcileri toplamları, kayıt sayılarını ve son ayları görebilir. 0.2.x ile oluşmuş Recorder geçmişi ve eski yedekler tam fatura özelliklerini hâlâ içerebilir. Yapılandırma formları HA'nın yönetici yetkilerine dayanır. HA erişimini, dosyaları ve yedekleri koruyun; gerçek faturaları, `.storage`, parolaları veya yedek arşivlerini GitHub'a koymayın. Fatura dosyası HA’nın özel dosya modu ile yazılır; Recorder, önceki yedekler ve HA’daki okuma yetkileri değişmez.

Entegrasyonu kaldırmak kayıtları ve Recorder geçmişini otomatik temizlemez.

## 6. Sınırlar ve sorun giderme

- Tek hane, kaynak başına tek aylık kayıt desteklenir. Çoklu sayaç, tarife hesabı, döviz dönüşümü ve PDF okuma yoktur.
- Para birimi/saat dilimi değişikliği geçmiş kayıtları yeniden değerlemez. Tam saat olmayan saat dilimleri reddedilir.
- İstatistikler başlangıç, her fatura ayı ve son tamamlanan saat için seyrek kümülatif noktalar kullanır. 0.4.1, projeksiyonu sürüm 3'e taşır; 0.3.x/0.4.0 geçmişi dahil yalnız altı Energy Ledger istatistiğini HA açıldıktan sonra yeniden kurar. Fatura kayıtları ve diğer istatistikler korunur. 0.4.2, Store `1.1` ve `1.2` şemalarını `1.3`’e taşır. Yükseltmeden önce yedek alın; sonra kayıt sayısını ve aylık/yıllık toplamları yeniden kontrol edin.
- Tek aktarım en fazla 360 satırdır. Kayan 120 aylık giriş penceresinin eski geçerli kayıtları düşürmemesi için kalıcı yerel defterin ayrı 10.000 kayıt güvenlik sınırı vardır.
- Boş kayıt defterindeki sıfır toplam, evin hiç tüketmediğini göstermez.
- İstatistik görünmüyorsa kaydın onaylandığını ve Recorder'ın çalıştığını kontrol edin; HA günlüklerinde `energy_ledger` arayın. Sorun ararken diğer çalışan Enerji kaynaklarını değiştirmeyin.

## 7. Test ve geliştirme

Depo kökünde sentetik birim ve kontrat testleri:

```sh
python -m unittest discover -s tests -v
```

Testler düzeltme, tekrar giriş, silme, bağımsız aylık toplamlar, hatalı girdiler, seyrek uzun geçmiş, tamamlanmamış saat, saat dilimi penceresi, saklanan kayıt bütünlüğü, çeviri ve import sınırlarını kapsar. Yönetici testleri gerçek sınıfları izole Store ve SQLite Recorder test nesneleriyle çalıştırır: eski saatlik noktalar, geçmiş aya aktarım, projeksiyon sürüm 2 geçişi, 10 eşzamanlı düzeltme, yeniden başlatma kurtarması, Store yazma ve Recorder hataları doğrulanır. Bunlar canlı Home Assistant kabulü, kapsamlı stres testi veya hassfest sertifikasyonu değildir. Kaynak kodundaki ağ sınırı testi paket yakalama değildir. Uygulama HA'nın `async_add_external_statistics` API'sini, kümülatif toplamları ve saat başı UTC zamanlarını kullanır.
