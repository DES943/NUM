#include <quiz.h>
#include <string.h>
#include "../update.h"
#include "../exam_probe.h"

/* Labo > Outils > Mise à jour : modèle de l'écran et messages du port 25
 * (docs/protocole.md, §8.9), lecture du mode examen d'un slot. */

using namespace Labo;
using namespace Labo::Update;

static size_t ImageMessage(uint8_t * out, uint8_t index, uint8_t total, uint8_t flags, uint32_t size,
                           const char * version, const char * patch, const char * date, const char * name) {
  size_t n = 0;
  out[n++] = static_cast<uint8_t>(Command::Image);
  out[n++] = index;
  out[n++] = total;
  out[n++] = flags;
  for (int i = 0; i < 4; i++) {
    out[n++] = static_cast<uint8_t>(size >> (8 * i));
  }
  const char * strings[] = {version, patch, date, name};
  for (const char * s : strings) {
    size_t length = strlen(s) + 1;
    memcpy(out + n, s, length);
    n += length;
  }
  return n;
}

QUIZ_CASE(labo_update_list) {
  Model model;
  uint8_t message[k_maxPayload];
  model.startListing(1000);
  quiz_assert(model.step() == Step::Listing && model.count() == 0);

  size_t n = ImageMessage(message, 0, 2, k_imageValid, 1260860, "1.0.0", "5692c7b", "16/12/2026 15:47", "epsilon.A.bin");
  quiz_assert(model.receive(message, n, 1100) == Event::None);
  n = ImageMessage(message, 1, 2, 0, 4096, "", "", "01/12/2026 09:00", "autre.bin");
  quiz_assert(model.receive(message, n, 1200) == Event::None);
  quiz_assert(model.step() == Step::Listing);        // l'écran attend la fin
  const uint8_t end[] = {static_cast<uint8_t>(Command::EndOfList), 2, 1};
  quiz_assert(model.receive(end, sizeof(end), 1300) == Event::Redraw);
  quiz_assert(model.step() == Step::List && model.count() == 2 && model.total() == 2);

  const Image * first = model.image(0);
  quiz_assert(strcmp(first->name, "epsilon.A.bin") == 0);
  quiz_assert(strcmp(first->version, "1.0.0") == 0 && strcmp(first->patch, "5692c7b") == 0);
  quiz_assert(strcmp(first->date, "16/12/2026 15:47") == 0);
  quiz_assert(first->size == 1260860 && first->valid());
  quiz_assert(SameBuild(first, "1.0.0", "5692c7b"));
  quiz_assert(!SameBuild(first, "1.0.0", "cf52c8a") && !SameBuild(first, "1.0.1", "5692c7b"));
  quiz_assert(!model.image(1)->valid());

  // Sélection bornée ; une image refusée par le Pi ne se choisit pas
  quiz_assert(!model.move(-1) && model.move(1) && !model.move(1));
  quiz_assert(!model.choose() && model.step() == Step::List);
  quiz_assert(model.move(-1) && model.choose() && model.step() == Step::Confirm);
  quiz_assert(model.cancel() && model.step() == Step::List);
  quiz_assert(model.choose() && model.start(2000) && model.step() == Step::Starting);
  quiz_assert(!model.start(2000));                   // pas deux fois

  // Refus du Pi (texte montré tel quel)
  uint8_t result[] = {static_cast<uint8_t>(Command::Result), 3, 'd', 'f', 'u', '-', 'u', 't', 'i', 'l', 0};
  quiz_assert(model.receive(result, sizeof(result), 2100) == Event::Redraw);
  quiz_assert(model.step() == Step::Failed && model.problem() == Problem::Refused);
  quiz_assert(strcmp(model.message(), "dfu-util") == 0);
}

QUIZ_CASE(labo_update_more_images_than_rows) {
  Model model;
  uint8_t message[k_maxPayload];
  model.startListing(0);
  for (uint8_t i = 0; i < 11; i++) {
    size_t n = ImageMessage(message, i, 11, k_imageValid, 1000, "1.0.0", "abc", "", "a.bin");
    model.receive(message, n, 10);
  }
  const uint8_t end[] = {static_cast<uint8_t>(Command::EndOfList), 11, 1};
  model.receive(end, sizeof(end), 20);
  quiz_assert(model.count() == k_maxImages && model.total() == 11);
  quiz_assert(!model.notesSupported());                 // module d'avant les notes
  // La liste défile : la rangée choisie reste parmi les k_visibleRows affichées
  for (int i = 0; i < k_maxImages - 1; i++) {
    quiz_assert(model.move(1));
    quiz_assert(model.selected() >= model.firstVisibleRow()
                && model.selected() < model.firstVisibleRow() + k_visibleRows);
  }
  quiz_assert(!model.move(1) && model.firstVisibleRow() == k_maxImages - k_visibleRows);
  for (int i = 0; i < k_maxImages - 1; i++) {
    model.move(-1);
  }
  quiz_assert(model.selected() == 0 && model.firstVisibleRow() == 0);
}

// IMAGE avec statut et note (module qui garde les notes)
static size_t NotedImage(uint8_t * out, uint8_t index, Status status, const char * note, const char * version,
                         const char * patch, const char * name) {
  size_t n = ImageMessage(out, index, 4, k_imageValid, 1000, version, patch, "16/12/2026 15:47", name);
  out[n++] = static_cast<uint8_t>(status);
  size_t length = strlen(note) + 1;
  memcpy(out + n, note, length);
  return n + length;
}

static void ListNoted(Model * model) {
  uint8_t message[k_maxPayload];
  model->startListing(0);
  // Le Pi envoie les stables d'abord, la plus récente en tête
  model->receive(message, NotedImage(message, 0, Status::Stable, "liaison USB sans WFI", "1.0.0", "2fd7319", "s1.bin"), 1);
  model->receive(message, NotedImage(message, 1, Status::Stable, "", "1.0.0", "8d14290", "s2.bin"), 1);
  model->receive(message, NotedImage(message, 2, Status::Bug, "\xc3\xa9" "cran noir", "1.0.0", "bad0bad", "b.bin"), 1);
  model->receive(message, NotedImage(message, 3, Status::Test, "", "1.0.0", "7f357dc", "t.bin"), 1);
  const uint8_t end[] = {static_cast<uint8_t>(Command::EndOfList), 4, k_listTool | k_listNotes};
  model->receive(end, sizeof(end), 2);
}

QUIZ_CASE(labo_update_status_and_note) {
  Model model;
  model.setInstalled("1.0.0", "7f357dc");
  ListNoted(&model);
  quiz_assert(model.step() == Step::List && model.count() == 4 && model.notesSupported());
  quiz_assert(model.image(0)->status == Status::Stable && strcmp(model.image(0)->note, "liaison USB sans WFI") == 0);
  quiz_assert(model.image(2)->status == Status::Bug && strcmp(model.image(2)->note, "\xc3\xa9" "cran noir") == 0);
  quiz_assert(model.image(3)->status == Status::Test && model.image(3)->note[0] == 0);
  quiz_assert(model.installed(model.image(3)) && !model.installed(model.image(0)));

  // Statut inconnu : sans statut ; note trop longue : coupée
  uint8_t message[k_maxPayload];
  char longNote[150];
  memset(longNote, 'n', sizeof(longNote) - 1);
  longNote[sizeof(longNote) - 1] = 0;
  model.startListing(10);
  model.receive(message, NotedImage(message, 0, static_cast<Status>(9), longNote, "1.0.0", "abc", "x.bin"), 11);
  quiz_assert(model.image(0)->status == Status::None && strlen(model.image(0)->note) == k_noteSize - 1);
}

QUIZ_CASE(labo_update_rollback_row) {
  Model model;
  model.setInstalled("1.0.0", "7f357dc");
  ListNoted(&model);
  // « Revenir à la dernière stable » : première rangée, désigne s1.bin
  quiz_assert(model.hasRollbackRow() && model.rowCount() == 5 && model.rollbackIndex() == 0);
  quiz_assert(model.isRollbackRow(0) && model.imageIndexOfRow(0) == 0 && model.imageIndexOfRow(1) == 0);
  quiz_assert(model.imageIndexOfRow(4) == 3);
  quiz_assert(model.choose() && strcmp(model.targetImage()->name, "s1.bin") == 0);
  quiz_assert(model.cancel());
  // Pas de « Revenir » quand la dernière stable est déjà installée
  model.setInstalled("1.0.0", "2fd7319");
  quiz_assert(!model.hasRollbackRow() && model.rowCount() == 4);
  // ni sans aucune stable
  Model none;
  uint8_t message[k_maxPayload];
  none.startListing(0);
  none.receive(message, NotedImage(message, 0, Status::Test, "", "1.0.0", "abc", "t.bin"), 1);
  const uint8_t end[] = {static_cast<uint8_t>(Command::EndOfList), 1, k_listNotes};
  none.receive(end, sizeof(end), 2);
  quiz_assert(!none.hasRollbackRow() && none.rowCount() == 1);
}

QUIZ_CASE(labo_update_bug_needs_two_confirmations) {
  Model model;
  model.setInstalled("1.0.0", "2fd7319");
  ListNoted(&model);
  quiz_assert(model.move(1) && model.move(1) && model.selectedImage()->status == Status::Bug);
  quiz_assert(model.choose() && model.step() == Step::Confirm);
  quiz_assert(!model.start(100) && model.step() == Step::ConfirmBug);   // première confirmation
  quiz_assert(model.cancel() && model.step() == Step::List);            // Retour : rien n'est envoyé
  quiz_assert(model.choose() && !model.start(100) && model.start(200));
  quiz_assert(model.step() == Step::Starting && strcmp(model.targetImage()->name, "b.bin") == 0);
  // Image non marquée bug : une seule confirmation
  ListNoted(&model);
  quiz_assert(model.choose() && model.start(300) && model.step() == Step::Starting);
}

QUIZ_CASE(labo_update_edit_status_and_note) {
  Model model;
  model.setInstalled("1.0.0", "7f357dc");
  ListNoted(&model);
  quiz_assert(!model.startEdit());                     // pas sur « Revenir à la dernière stable »
  quiz_assert(model.move(1) && model.move(1) && model.move(1));   // b.bin (bug)
  quiz_assert(model.startEdit() && model.step() == Step::Edit);
  quiz_assert(model.editStatus() == Status::Bug && strcmp(model.editNote(), "\xc3\xa9" "cran noir") == 0);
  // Statut : Droite = suivant, en boucle (stable, test, bug, obsolète)
  quiz_assert(model.editCycle(1) && model.editStatus() == Status::Obsolete);
  quiz_assert(model.editCycle(1) && model.editStatus() == Status::Stable);
  quiz_assert(model.editCycle(-1) && model.editStatus() == Status::Obsolete);
  quiz_assert(!model.editType("x"));                   // pas sur le champ note
  quiz_assert(model.editMoveField(1) && !model.editMoveField(1) && !model.editCycle(1));
  // Note : effacement d'un caractère UTF-8 entier, frappe bornée à 60 caractères
  quiz_assert(model.editErase(false) && strcmp(model.editNote(), "\xc3\xa9" "cran noi") == 0);
  quiz_assert(model.editErase(true) && model.editNote()[0] == 0 && !model.editErase(false));
  for (int i = 0; i < k_noteMaxGlyphs; i++) {
    quiz_assert(model.editType("a"));
  }
  quiz_assert(!model.editType("b") && GlyphCount(model.editNote()) == k_noteMaxGlyphs);
  model.editErase(true);
  model.editType("ok");
  // OK : NOTER part, la liste est redemandée et b.bin reste choisie
  uint8_t out[k_maxPayload];
  size_t n = model.commitEdit(out, sizeof(out), 500);
  const uint8_t expected[] = {0x05, 'b', '.', 'b', 'i', 'n', 0, 4, 'o', 'k', 0};
  quiz_assert(n == sizeof(expected) && memcmp(out, expected, n) == 0);
  quiz_assert(model.step() == Step::Listing);
  uint8_t message[k_maxPayload];
  model.receive(message, NotedImage(message, 0, Status::Stable, "", "1.0.0", "2fd7319", "s1.bin"), 501);
  model.receive(message, NotedImage(message, 1, Status::Test, "", "1.0.0", "7f357dc", "t.bin"), 501);
  model.receive(message, NotedImage(message, 2, Status::Obsolete, "ok", "1.0.0", "bad0bad", "b.bin"), 501);
  const uint8_t end[] = {static_cast<uint8_t>(Command::EndOfList), 3, k_listNotes};
  model.receive(end, sizeof(end), 502);
  quiz_assert(model.step() == Step::List && model.selectedImage() != nullptr);
  quiz_assert(strcmp(model.selectedImage()->name, "b.bin") == 0 && model.selected() == 3);
  // Retour annule l'édition ; un module sans notes ne la permet pas
  quiz_assert(model.startEdit() && model.cancel() && model.step() == Step::List);
  Model old;
  old.startListing(0);
  size_t m = ImageMessage(message, 0, 1, k_imageValid, 1, "1.0.0", "abc", "", "a.bin");
  old.receive(message, m, 1);
  const uint8_t oldEnd[] = {static_cast<uint8_t>(Command::EndOfList), 1, 1};
  old.receive(oldEnd, sizeof(oldEnd), 2);
  quiz_assert(old.image(0)->status == Status::None && old.image(0)->note[0] == 0 && !old.startEdit());
}

QUIZ_CASE(labo_update_timeouts_and_bad_messages) {
  Model model;
  model.startListing(1000);
  quiz_assert(model.tick(1000 + k_listTimeoutMs) == Event::None);
  quiz_assert(model.tick(1001 + k_listTimeoutMs) == Event::Redraw);
  quiz_assert(model.step() == Step::Failed && model.problem() == Problem::NoAnswer);
  quiz_assert(model.tick(999999) == Event::None);

  // Messages tronqués ou inconnus : ignorés
  model.startListing(0);
  const uint8_t shortImage[] = {static_cast<uint8_t>(Command::Image), 0, 1, 1, 0, 0};
  quiz_assert(model.receive(shortImage, sizeof(shortImage), 1) == Event::None && model.count() == 0);
  const uint8_t noStrings[] = {static_cast<uint8_t>(Command::Image), 0, 1, 1, 0, 0, 0, 0, 'a', 'b'};
  quiz_assert(model.receive(noStrings, sizeof(noStrings), 1) == Event::None && model.count() == 0);
  const uint8_t unknown[] = {0x7F, 1, 2};
  quiz_assert(model.receive(unknown, sizeof(unknown), 1) == Event::None);
  quiz_assert(model.receive(unknown, 0, 1) == Event::None);
  const uint8_t shortFlash[] = {static_cast<uint8_t>(Command::Flash), 1, 2};
  quiz_assert(model.receive(shortFlash, sizeof(shortFlash), 1) == Event::None);

  // Nom trop long : coupé, jamais de débordement
  uint8_t message[k_maxPayload];
  char longName[100];
  memset(longName, 'x', sizeof(longName) - 1);
  longName[sizeof(longName) - 1] = 0;
  size_t n = ImageMessage(message, 0, 1, k_imageValid, 1, "123456789012345678901234", "1234567890123", "", longName);
  quiz_assert(model.receive(message, n, 2) == Event::None && model.count() == 1);
  quiz_assert(strlen(model.image(0)->name) == k_nameSize - 1);
  quiz_assert(strlen(model.image(0)->version) == k_versionSize - 1);
  quiz_assert(strlen(model.image(0)->patch) == k_patchSize - 1);
}

QUIZ_CASE(labo_update_flash_request_and_done) {
  // FLASH du Pi (« num flash ») : accepté quel que soit l'écran
  Model model;
  const uint8_t flash[] = {static_cast<uint8_t>(Command::Flash), 0x3C, 0x3D, 0x13, 0x00};
  quiz_assert(model.receive(flash, sizeof(flash), 1) == Event::EnterDfu);
  quiz_assert(model.flashSize() == 0x133D3C);

  // Après le redémarrage : le Pi confirme la version, ou dit ce qui ne va pas
  model.startDone();
  quiz_assert(model.step() == Step::Done && model.resultCode() == 0xFF);
  const uint8_t ok[] = {static_cast<uint8_t>(Command::Result), 0, 0};
  quiz_assert(model.receive(ok, sizeof(ok), 2) == Event::Redraw);
  quiz_assert(model.step() == Step::Done && model.resultCode() == 0);
  const uint8_t bad[] = {static_cast<uint8_t>(Command::Result), 5, 'v', 0};
  quiz_assert(model.receive(bad, sizeof(bad), 3) == Event::Redraw);
  quiz_assert(model.step() == Step::Done && model.resultCode() == 5 && strcmp(model.message(), "v") == 0);
}

QUIZ_CASE(labo_update_encoding) {
  uint8_t out[64];
  quiz_assert(Model::EncodeList(out, sizeof(out)) == 1 && out[0] == 0x01);
  size_t l = Model::EncodeList(out, sizeof(out), "1.0.0", "2fd7319");
  const uint8_t list[] = {0x01, '1', '.', '0', '.', '0', 0, '2', 'f', 'd', '7', '3', '1', '9', 0};
  quiz_assert(l == sizeof(list) && memcmp(out, list, l) == 0);
  quiz_assert(Model::EncodeList(out, 4, "1.0.0", "2fd7319") == 1);     // trop petit : LISTE simple
  quiz_assert(Model::EncodeNote(out, sizeof(out), "a.bin", Status::None, "") == 0);
  quiz_assert(Model::EncodeNote(out, 8, "a.bin", Status::Test, "trop long") == 0);
  size_t n = Model::EncodeInstall(out, sizeof(out), "epsilon.A.bin");
  quiz_assert(n == 15 && out[0] == 0x02 && memcmp(out + 1, "epsilon.A.bin", 14) == 0);
  quiz_assert(Model::EncodeInstall(out, 8, "epsilon.A.bin") == 0);
  quiz_assert(Model::EncodeInstall(out, sizeof(out), "") == 0);
  n = Model::EncodeState(out, sizeof(out), k_stateAfterUpdate, "1.0.0", "5692c7b");
  const uint8_t expected[] = {0x03, 0x02, '1', '.', '0', '.', '0', 0, '5', '6', '9', '2', 'c', '7', 'b', 0};
  quiz_assert(n == sizeof(expected) && memcmp(out, expected, n) == 0);
  quiz_assert(Model::EncodeState(out, 10, 0, "1.0.0", "5692c7b") == 0);
  n = Model::EncodeReady(out, sizeof(out), ReadyCode::ExamMode);
  quiz_assert(n == 2 && out[0] == 0x04 && out[1] == 1);
}

QUIZ_CASE(labo_update_wrap) {
  char line[64];
  const char * text = "dfu-util absent du module : relancez l'installation";
  quiz_assert(WrapLine(text, 26, 0, line, sizeof(line)) && strcmp(line, "dfu-util absent du module") == 0);
  quiz_assert(WrapLine(text, 26, 1, line, sizeof(line)) && strcmp(line, ": relancez l'installation") == 0);
  quiz_assert(!WrapLine(text, 26, 2, line, sizeof(line)));
  quiz_assert(!WrapLine("", 26, 0, line, sizeof(line)));
  quiz_assert(WrapLine("court", 26, 0, line, sizeof(line)) && strcmp(line, "court") == 0);
  // Mot plus long que la ligne : coupé
  quiz_assert(WrapLine("abcdefghij", 4, 0, line, sizeof(line)) && strcmp(line, "abcd") == 0);
  quiz_assert(WrapLine("abcdefghij", 4, 2, line, sizeof(line)) && strcmp(line, "ij") == 0);
  // Les accents combinants ne comptent pas (e + U+0301)
  quiz_assert(WrapLine("e\xcc\x81te\xcc\x81 fini", 3, 0, line, sizeof(line)) && strcmp(line, "e\xcc\x81te\xcc\x81") == 0);
}

/* ---------- Mode examen d'un slot (comme le bootloader 1.1.4) ---------- */

QUIZ_CASE(labo_exam_probe_decoders) {
  using namespace ExamProbe;
  // Epsilon ≤ 15 : zone effacée = aucun ; bits à 0 en tête = mode
  uint8_t area[64];
  memset(area, 0xFF, sizeof(area));
  quiz_assert(Fetch15(area, area + sizeof(area)) == 0);
  area[0] = 0x7F;
  quiz_assert(Fetch15(area, area + sizeof(area)) == 1);
  area[0] = 0x3F;
  quiz_assert(Fetch15(area, area + sizeof(area)) == 2);
  area[0] = 0x00; area[1] = 0x00; area[2] = 0x1F;
  quiz_assert(Fetch15(area, area + sizeof(area)) == 3);
  area[2] = 0x0F;
  quiz_assert(Fetch15(area, area + sizeof(area)) == 0);     // 4 zéros : retour à « aucun »
  memset(area, 0, sizeof(area));
  quiz_assert(Fetch15(area, area + sizeof(area)) == 0);     // secteur usé

  // Epsilon 16 : octet avant le premier FF ; 17-18 : deux avant
  memset(area, 0xFF, sizeof(area));
  quiz_assert(Fetch16(area, area + sizeof(area)) == 0 && Fetch1718(area, area + sizeof(area)) == 0);
  area[0] = 0x00; area[1] = 0x01;
  quiz_assert(Fetch16(area, area + sizeof(area)) == 1);
  area[2] = 0x00;
  quiz_assert(Fetch1718(area, area + sizeof(area)) == 1);

  // Epsilon ≥ 19 : dernier mot écrit, son plus grand octet
  memset(area, 0xFF, sizeof(area));
  quiz_assert(Fetch19(area, area + sizeof(area)) == 0);
  area[10] = 0x00; area[11] = 0x00;
  quiz_assert(Fetch19(area, area + sizeof(area)) == 0);     // écrit, mais « aucun »
  area[12] = 0x01; area[13] = 0x00;
  quiz_assert(Fetch19(area, area + sizeof(area)) == 1);
  area[14] = 0x00; area[15] = 0x03;
  quiz_assert(Fetch19(area, area + sizeof(area)) == 3);
  area[16] = 0x00; area[17] = 0x00;
  quiz_assert(Fetch19(area, area + sizeof(area)) == 0);     // sortie du mode examen
}

QUIZ_CASE(labo_exam_probe_areas) {
  using namespace ExamProbe;
  Area area = AreaFor("15.5.0");      // NUM (noyau Upsilon)
  quiz_assert(area.start == 0x1000 && area.end == 0x3000 && area.decoder == 15);
  area = AreaFor("16.3.0");
  quiz_assert(area.start == 0x3F0000 && area.end == 0x400000 && area.decoder == 16);
  area = AreaFor("18.2.0");
  quiz_assert(area.start == 0x3F0000 && area.decoder == 17);
  area = AreaFor("21.3.0");
  quiz_assert(area.start == 0x3F0000 && area.decoder == 19);
  area = AreaFor("26.4.1");           // Epsilon du slot B
  quiz_assert(area.start == 0x3F0400 && area.end == 0x400000 && area.decoder == 19);

  // En-tête : sans les deux mots magiques, le bootloader ne démarre pas le slot
  uint8_t header[0x20];
  memset(header, 0xFF, sizeof(header));
  quiz_assert(!ValidSlot(header));
  const uint8_t magic[] = {0xF0, 0x0D, 0xC0, 0xDE};
  memcpy(header + 0x08, magic, 4);
  quiz_assert(!ValidSlot(header));
  memcpy(header + 0x1C, magic, 4);
  quiz_assert(ValidSlot(header));
}
