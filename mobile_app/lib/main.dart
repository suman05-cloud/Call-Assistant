import 'dart:async';
import 'dart:convert';
import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'assistant_page.dart';
import 'backend.dart';

void main() => runApp(const CapabilityApp());

class CapabilityApp extends StatelessWidget {
  const CapabilityApp({super.key});
  @override
  Widget build(BuildContext context) => MaterialApp(
    title: "Suman's Call Diagnostics",
    theme: ThemeData(colorSchemeSeed: Colors.teal, useMaterial3: true),
    darkTheme: ThemeData(colorSchemeSeed: Colors.teal, brightness: Brightness.dark, useMaterial3: true),
    home: AssistantPage(diagnostics: () => const DiagnosticsPage()),
  );
}

class DiagnosticsPage extends StatefulWidget {
  const DiagnosticsPage({super.key});
  @override
  State<DiagnosticsPage> createState() => _DiagnosticsPageState();
}

class _DiagnosticsPageState extends State<DiagnosticsPage> {
  static const methods = Backend.capabilities;
  final number = TextEditingController();
  final log = <String>[];
  List<Map<String, dynamic>> calls = [];
  StreamSubscription<dynamic>? subscription;
  bool consent = false;
  bool busy = false;
  String status = 'Refresh to inspect device capabilities.';

  @override
  void initState() {
    super.initState();
    subscription = Backend.callEvents.listen((event) {
      final data = Map<String, dynamic>.from(event as Map);
      if (!mounted) return;
      setState(() {
        calls = (data['calls'] as List? ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
        log.insert(0, jsonEncode(data));
        if (log.length > 100) log.removeLast();
      });
    }, onError: (Object e) { if (mounted) setState(() => status = '$e'); });
  }

  Future<void> invoke(String method, [Map<String, dynamic>? args]) async {
    setState(() => busy = true);
    try {
      final result = await methods.invokeMethod<dynamic>(method, args);
      if (mounted) setState(() => status = const JsonEncoder.withIndent('  ').convert(result));
    } on PlatformException catch (e) {
      if (mounted) setState(() => status = '${e.code}: ${e.message}');
    } on MissingPluginException {
      if (mounted) setState(() => status = 'Android device required. Native plugin is unavailable.');
    } finally {
      if (mounted) setState(() {
        busy = false;
        if (method == 'probeMicrophone') consent = false;
      });
    }
  }

  @override
  void dispose() { subscription?.cancel(); number.dispose(); super.dispose(); }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text("Suman's Call Diagnostics")),
    body: ListView(padding: const EdgeInsets.all(20), children: [
      const Text('Cellular feasibility • manual test only', style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold)),
      const SizedBox(height: 12),
      const Text('AI answering is OFF. This app temporarily replaces your phone UI when chosen as default dialer. Test with a consenting caller, then restore Samsung Phone in Settings → Apps → Choose default apps → Phone app.'),
      const SizedBox(height: 12),
      Wrap(spacing: 8, runSpacing: 8, children: [
        FilledButton(onPressed: busy ? null : () => invoke('snapshot'), child: const Text('Refresh diagnostics')),
        OutlinedButton(onPressed: busy ? null : () => invoke('requestPermissions'), child: const Text('Request permissions')),
        OutlinedButton(onPressed: busy ? null : () => invoke('requestDialerRole'), child: const Text('Choose default dialer')),
      ]),
      const SizedBox(height: 16),
      TextField(controller: number, keyboardType: TextInputType.phone, decoration: const InputDecoration(labelText: 'Number to dial manually', border: OutlineInputBorder())),
      TextButton(onPressed: busy ? null : () => invoke('dial', {'number': number.text}), child: const Text('Place call using Android Telecom')),
      for (final call in calls) Card(child: Padding(padding: const EdgeInsets.all(12), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('${call['number'] ?? 'Number unavailable'} • ${call['state']}'),
        Text('Call ${call['id']} • ${call['direction']}'),
        Wrap(spacing: 8, children: [
          FilledButton(onPressed: busy || call['state'] != 'RINGING' ? null : () => invoke('answer', {'id': call['id']}), child: const Text('Answer')),
          OutlinedButton(onPressed: busy ? null : () => invoke('disconnect', {'id': call['id']}), child: const Text('End call')),
        ]),
      ]))),
      if (calls.isEmpty) const Padding(padding: EdgeInsets.symmetric(vertical: 16), child: Text('No calls observed. Grant the dialer role and make a test SIM call to this phone.')),
      CheckboxListTile(contentPadding: EdgeInsets.zero, value: consent, onChanged: busy ? null : (v) => setState(() => consent = v ?? false), title: const Text('Everyone on this test call consents to a 3-second microphone probe.'), subtitle: const Text('Samples stay in memory and are discarded. This does not prove remote caller audio capture.')),
      FilledButton.tonal(onPressed: busy || !consent ? null : () => invoke('probeMicrophone', {'consent': true}), child: const Text('Measure microphone for 3 seconds')),
      const SizedBox(height: 16),
      const Text('Direct caller audio capture: UNSUPPORTED for an ordinary app. Telephone uplink injection: UNSUPPORTED through public app APIs. Speaker playback is not uplink injection.'),
      const Divider(height: 32),
      if (busy) const LinearProgressIndicator(),
      SelectableText(status),
      const Divider(height: 32),
      Row(children: [const Expanded(child: Text('Private event log (memory only)')), TextButton(onPressed: () => setState(() => log.clear()), child: const Text('Clear'))]),
      const Text('The log may contain phone numbers. Copy only if you intend to export them.'),
      TextButton(onPressed: () async { await Clipboard.setData(ClipboardData(text: log.join('\n'))); }, child: const Text('Copy event log')),
      SelectableText(log.join('\n\n')),
    ]),
  );
}
