import 'package:flutter/material.dart';

/// Palette visuelle IMARA. Les valeurs métier et les sources de données
/// restent indépendantes de ce thème.
class Palette {
  static const bg = Color(0xFF080808);
  static const surface = Color(0xFF111111);
  static const surface2 = Color(0xFF191919);
  static const border = Color(0xFF292929);
  static const gold = Color(0xFFE7BD58);
  static const goldDeep = Color(0xFFB8892B);
  static const text = Color(0xFFF3EEE2);
  static const muted = Color(0xFF96918A);
  static const green = Color(0xFF32C987);
  static const red = Color(0xFFE65359);
  static const amber = Color(0xFFF2A93B);
}

ThemeData buildTheme() {
  const scheme = ColorScheme.dark(
    primary: Palette.gold,
    onPrimary: Colors.black,
    secondary: Palette.goldDeep,
    surface: Palette.surface,
    onSurface: Palette.text,
    error: Palette.red,
  );

  final compactShape = RoundedRectangleBorder(
    borderRadius: BorderRadius.circular(11),
  );

  return ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    scaffoldBackgroundColor: Palette.bg,
    appBarTheme: const AppBarTheme(
      backgroundColor: Palette.bg,
      foregroundColor: Palette.text,
      elevation: 0,
      centerTitle: false,
      titleTextStyle: TextStyle(
        color: Palette.text,
        fontSize: 16,
        fontWeight: FontWeight.w800,
      ),
    ),
    navigationBarTheme: NavigationBarThemeData(
      height: 66,
      backgroundColor: Palette.surface,
      indicatorColor: const Color(0x33E7BD58),
      labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
      iconTheme: WidgetStateProperty.resolveWith((states) => IconThemeData(
        color: states.contains(WidgetState.selected) ? Palette.gold : Palette.muted,
        size: 21,
      )),
      labelTextStyle: WidgetStateProperty.resolveWith((states) => TextStyle(
        fontSize: 10,
        fontWeight: states.contains(WidgetState.selected) ? FontWeight.w800 : FontWeight.w500,
        color: states.contains(WidgetState.selected) ? Palette.gold : Palette.muted,
      )),
    ),
    inputDecorationTheme: InputDecorationTheme(
      isDense: true,
      filled: true,
      fillColor: Palette.surface2,
      contentPadding: const EdgeInsets.symmetric(horizontal: 13, vertical: 12),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: Palette.border),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: Palette.border),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: Palette.gold),
      ),
      labelStyle: const TextStyle(color: Palette.muted, fontSize: 12),
    ),
    elevatedButtonTheme: ElevatedButtonThemeData(
      style: ElevatedButton.styleFrom(
        backgroundColor: Palette.gold,
        foregroundColor: Colors.black,
        minimumSize: const Size.fromHeight(44),
        shape: compactShape,
        textStyle: const TextStyle(fontWeight: FontWeight.w800, letterSpacing: 0.4),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: Palette.gold,
        foregroundColor: Colors.black,
        minimumSize: const Size.fromHeight(42),
        shape: compactShape,
        textStyle: const TextStyle(fontWeight: FontWeight.w800),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: Palette.text,
        side: const BorderSide(color: Palette.border),
        shape: compactShape,
      ),
    ),
    segmentedButtonTheme: SegmentedButtonThemeData(
      style: ButtonStyle(
        visualDensity: VisualDensity.compact,
        padding: WidgetStateProperty.all(
          const EdgeInsets.symmetric(horizontal: 10, vertical: 9),
        ),
        textStyle: WidgetStateProperty.all(
          const TextStyle(fontSize: 11, fontWeight: FontWeight.w700),
        ),
        backgroundColor: WidgetStateProperty.resolveWith((states) =>
          states.contains(WidgetState.selected) ? Palette.gold : Palette.surface),
        foregroundColor: WidgetStateProperty.resolveWith((states) =>
          states.contains(WidgetState.selected) ? Colors.black : Palette.muted),
        side: WidgetStateProperty.all(const BorderSide(color: Palette.border)),
        shape: WidgetStateProperty.all(compactShape),
      ),
    ),
    chipTheme: ChipThemeData(
      backgroundColor: Palette.surface2,
      selectedColor: const Color(0x33E7BD58),
      side: const BorderSide(color: Palette.border),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(9)),
      labelStyle: const TextStyle(color: Palette.text, fontSize: 11),
    ),
    floatingActionButtonTheme: const FloatingActionButtonThemeData(
      backgroundColor: Palette.gold,
      foregroundColor: Colors.black,
    ),
    dividerColor: Palette.border,
  );
}
