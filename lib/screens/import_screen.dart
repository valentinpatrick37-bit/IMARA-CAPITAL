import 'dart:convert';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import '../app_language.dart';
import '../app_language.dart';
import '../pine_import.dart';
import '../repo.dart';
import '../theme.dart';
import '../util.dart';
import '../widgets.dart';

class ImportScreen extends StatefulWidget {
  const ImportScreen({super.key});
  @override
  State<ImportScreen> createState() => _ImportScreenState();
}

class _ImportScreenState extends State<ImportScreen> {
  String? fileName;
  ParsedPine? parsed;
  int fresh = 0;
  int same = 0;
  int changed = 0;
  Rows toWrite = [];
  bool busy = false;
  bool done = false;
  String? msg;

  Future<void> pick() async {
    setState(() {
      busy = true;
      msg = null;
      done = false;
    });
    try {
      final res = await FilePicker.platform.pickFiles(type: FileType.any, withData: true);
      if (res == null || res.files.isEmpty) {
        setState(() => busy = false);
        return;
      }
      final f = res.files.single;
      final bytes = f.bytes;
      if (bytes == null) throw 'Lecture du fichier impossible';
      final p = parsePineLog(utf8.decode(bytes, allowMalformed: true));
      if (p.rows.isEmpty) throw 'Aucun signal valide dans ce fichier';
      final existing = await Repo.existingSignals(p.rows.map((r) => r['fingerprint'] as String).toList());
      var n = 0;
      var s = 0;
      var c = 0;
      final write = <Map<String, dynamic>>[];
      for (final row in p.rows) {
        final ex = existing[row['fingerprint'] as String];
        if (ex == null) {
          n++;
          write.add(row);
        } else {
          final r0 = toD(ex['r']) ?? 0.0;
          final r1 = toD(row['r']) ?? 0.0;
          if ('${ex['result']}' != '${row['result']}' || (r0 - r1).abs() > 1e-9) {
            c++;
            write.add(row);
          } else {
            s++;
          }
        }
      }
      if (!mounted) return;
      setState(() {
        fileName = f.name;
        parsed = p;
        fresh = n;
        same = s;
        changed = c;
        toWrite = write;
        busy = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        msg = e is String ? e : e.toString();
        parsed = null;
        busy = false;
      });
    }
  }

  Future<void> doImport() async {
    setState(() => busy = true);
    try {
      await Repo.upsertSignals(toWrite);
      bump();
      if (!mounted) return;
      setState(() {
        done = true;
        busy = false;
        msg = '${toWrite.length} signaux écrits (${fresh} nouveaux, ${changed} mis à jour).';
        toWrite = [];
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        msg = e.toString();
        busy = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = parsed;
    return Scaffold(
      appBar: AppBar(title: Text(AppLanguage.tr('Importer le log Pine'))),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          const Panel(
            child: Text(AppLanguage.tr('Export « Pine Logs » de TradingView (CSV Date,Message). Les doublons sont détectés avec strategy + heure UTC + direction + prix d’entrée : réimporter un fichier ne duplique rien.'),
              style: TextStyle(color: Palette.muted),
            ),
          ),
          ElevatedButton(onPressed: busy ? null : pick, child: Text(AppLanguage.tr('CHOISIR UN FICHIER CSV'))),
          const SizedBox(height: 16),
          if (busy) const Center(child: CircularProgressIndicator(color: Palette.gold)),
          if (msg != null)
            Panel(accent: done ? Palette.green : Palette.red, child: Text(msg!)),
          if (p != null && !done) ...[
            SectionTitle(fileName ?? 'Aperçu'),
            Panel(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      Pill('$fresh NOUVEAUX', Palette.green),
                      Pill('$same DOUBLONS IGNORÉS', Palette.muted),
                      Pill('$changed MIS À JOUR', Palette.amber),
                      if (p.badLines > 0) Pill('${p.badLines} LIGNES INVALIDES', Palette.red),
                      if (p.inFileDuplicates > 0) Pill('${p.inFileDuplicates} DOUBLONS DANS LE FICHIER', Palette.muted),
                    ],
                  ),
                  const SizedBox(height: 12),
                  Text(AppLanguage.tr('${p.rows.length} signaux lus'), style: const TextStyle(color: Palette.muted)),
                ],
              ),
            ),
            ElevatedButton(
              onPressed: busy || toWrite.isEmpty ? null : doImport,
              child: Text(toWrite.isEmpty ? 'RIEN À IMPORTER' : 'IMPORTER ${toWrite.length} SIGNAUX'),
            ),
          ],
        ],
      ),
    );
  }
}
