import 'package:flutter/material.dart';

/// Toutes les couleurs de l'app sont ici : change-les à un seul endroit.
class Palette {
  static const bg = Color(0xFF050505);
  static const surface = Color(0xFF111111);
  static const surface2 = Color(0xFF1A1A1A);
  static const border = Color(0xFF2B2619);
  static const gold = Color(0xFFE2B857);
  static const goldDeep = Color(0xFFB8892B);
  static const text = Color(0xFFF3EEE2);
  static const muted = Color(0xFF9B9588);
  static const green = Color(0xFF2EC27E);
  static const red = Color(0xFFE5484D);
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
  return ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    scaffoldBackgroundColor: Palette.bg,
    appBarTheme: const AppBarTheme(
      backgroundColor: Palette.bg,
      foregroundColor: Palette.text,
      elevation: 0,
      centerTitle: false,
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: Palette.surface,
      indicatorColor: const Color(0x33E2B857),
      labelTextStyle: WidgetStateProperty.all(
        const TextStyle(fontSize: 11, color: Palette.text),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: Palette.surface2,
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: Palette.border),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: Palette.border),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: Palette.gold),
      ),
      labelStyle: const TextStyle(color: Palette.muted),
    ),
    elevatedButtonTheme: ElevatedButtonThemeData(
      style: ElevatedButton.styleFrom(
        backgroundColor: Palette.gold,
        foregroundColor: Colors.black,
        minimumSize: const Size.fromHeight(52),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
        textStyle: const TextStyle(fontWeight: FontWeight.w800, letterSpacing: 1.5),
      ),
    ),
    floatingActionButtonTheme: const FloatingActionButtonThemeData(
      backgroundColor: Palette.gold,
      foregroundColor: Colors.black,
    ),
    dividerColor: Palette.border,
  );
}
