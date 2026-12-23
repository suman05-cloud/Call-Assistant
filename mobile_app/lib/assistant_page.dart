import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'backend.dart';

const kModes = [
  'Sleeping',
  'Eating',
  'Exam',
  'Meeting',
  'Busy',
  'Driving',
  'Studying',
  'Do Not Disturb',
  'Available',
  'Custom',
];

class AssistantPage extends StatefulWidget {
  final Widget Function() diagnostics;
  const AssistantPage({super.key, required this.diagnostics});
  @override
  State<AssistantPage> createState() => _AssistantPageState();
}

class _AssistantPageState extends State<AssistantPage> with WidgetsBindingObserver {
  final backend = Backend();
  final input = TextEditingController();
  final caller = TextEditingController();
  final greeting = TextEditingController();
  final search = TextEditingController();
  Map<String, dynamic>? status;
  Map<String, dynamic>? system;
  List<dynamic> history = [];
  List<dynamic> contacts = [];
  String message = 'Connecting to your paired laptop…';
  String? session;
  String response = '';
  String transcript = '';
  String language = 'auto';
  String mode = 'Available';
  int minutes = 60;
  int retention = 7;
  int answerDelaySeconds = 3;
  int selected = 0;
  bool consent = false;
  bool busy = false;
  bool recording = false;
  bool generating = false;
  bool storeTranscripts = false;
  bool live = true;
  bool dialerRoleHeld = false;
  WebSocket? audio;
  WebSocket? events;
  StreamSubscription<dynamic>? microphone;
  StreamSubscription<dynamic>? callSub;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    microphone = const EventChannel('suman/microphone').receiveBroadcastStream().listen((dynamic item) {
      final event = Map<String, dynamic>.from(item as Map);
      if (event['type'] == 'pcm' && recording) audio?.add(event['data']);
      if (event['type'] == 'stopped' && recording) {
        if (mounted) setState(() { recording = false; generating = true; });
        audio?.add(jsonEncode({'type': 'commit'}));
      }
      if (event['type'] == 'error') showError(event['message']);
    }, onError: showError);
    callSub = Backend.callEvents.listen(onPhoneCallEvent, onError: (Object _) {});
    connect();
  }

  Future<void> onPhoneCallEvent(dynamic raw) async {
    final event = Map<String, dynamic>.from(raw as Map);
    final name = event['event'] as String?;
    final id = event['id'] as String?;
    if (name == 'AI_CALL_ACTIVE' && id != null && backend.paired) {
      final callsList = (event['calls'] as List? ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
      final match = callsList.cast<Map<String, dynamic>?>().firstWhere((c) => c?['id'] == id, orElse: () => null);
      try {
        await backend.json('POST', '/call/incoming', {
          'call_id': id,
          'caller_name': (match?['callerName'] as String?) ?? '',
          'caller_number': (match?['number'] as String?) ?? '',
          'speakerphone_active': true,
        });
        if (mounted) setState(() => message = 'AI answered incoming call on speakerphone • Laptop conversation started');
      } catch (e) {
        showError(e);
      }
    } else if (name == 'AI_CALL_ENDED' && id != null && backend.paired) {
      try {
        await backend.json('POST', '/call/ended', {'call_id': id});
        if (mounted) setState(() => message = 'Incoming AI call ended • Summary saving');
      } catch (_) {}
    } else if (name == 'AI_SKIPPED_BRIDGE_OFFLINE') {
      if (mounted) setState(() => message = 'Incoming call kept manual: laptop Acoustic Bridge is not armed.');
    } else if (name == 'AI_SKIPPED_BYPASS') {
      if (mounted) setState(() => message = 'Bypass contact called • Kept manual.');
    }
  }

  Future<void> syncNativeConfig() async {
    try {
      final bypass = contacts
          .where((c) => c['policy'] == 'bypass')
          .map((c) => c['number'] as String)
          .toList();
      await Backend.native.invokeMethod('setAutoAnswerConfig', {
        'enabled': status?['enabled'] == true,
        'bridgeConnected': status?['bridge_connected'] == true,
        'delaySeconds': answerDelaySeconds,
        'bypassNumbers': bypass,
      });
      final snap = await Backend.capabilities.invokeMethod<dynamic>('snapshot');
      if (snap is Map && mounted) {
        setState(() => dialerRoleHeld = snap['dialerRoleHeld'] == true);
      }
    } catch (_) {}
  }

  void showError(Object? error) {
    if (mounted) setState(() { message = '$error'; busy = false; generating = false; });
  }

  Future<void> action(Future<void> Function() task) async {
    if (busy) return;
    setState(() => busy = true);
    try { await task(); } catch (e) { showError(e); }
    finally { if (mounted) setState(() => busy = false); }
  }

  Future<void> connect() => action(() async {
    await backend.load();
    await refresh();
    await events?.close();
    events = await backend.socket('/ws/events');
    events!.listen((dynamic raw) async {
      final event = jsonDecode(raw as String) as Map<String, dynamic>;
      if (event['type'] == 'summary' || event['type'] == 'urgency') {
        try {
          await Backend.native.invokeMethod('notify', {'text': '${event['urgency']} • ${event['type'] == 'summary' ? 'New conversation summary' : 'Advisory urgency flag'}'});
          await refreshHistory();
        } catch (e) { showError(e); }
      } else if (event['type'] == 'bridge_status') {
        await refresh();
      }
    }, onError: showError, onDone: () {
      if (mounted && live) setState(() => message = 'Event connection closed. Reconnect to synchronize summaries.');
    });
    if (mounted) setState(() => message = 'Connected securely to laptop backend.');
  });

  Future<void> refresh() async {
    final data = Map<String, dynamic>.from(await backend.json('GET', '/assistant/status') as Map);
    final performance = Map<String, dynamic>.from(await backend.json('GET', '/system/status') as Map);
    final list = await backend.json('GET', '/contacts') as List;
    if (!mounted) return;
    setState(() {
      status = data; system = performance; contacts = list;
      mode = data['mode']['name'] as String;
      language = data['settings']['preferred_language'] as String;
      retention = data['settings']['retention_days'] as int;
      storeTranscripts = data['settings']['store_transcripts'] as bool;
      answerDelaySeconds = (data['settings']['answer_delay_seconds'] as int?) ?? 3;
    });
    await refreshHistory();
    await syncNativeConfig();
  }

  Future<void> refreshHistory() async {
    final records = await backend.json('GET', '/calls?q=${Uri.encodeQueryComponent(search.text)}') as List;
    if (mounted) setState(() => history = records);
  }

  Future<void> setQuickMode(String selectedMode) => action(() async {
    await backend.json('POST', '/assistant/mode', {
      'name': selectedMode,
      'duration_minutes': minutes,
      'greeting': greeting.text,
    });
    await refresh();
  });

  Future<void> begin() => action(() async {
    if (!consent) throw StateError('Consent is required before transcription and summaries.');
    final value = await backend.json('POST', '/conversation/start', {'consent': true, 'caller_name': caller.text, 'language': language, 'transport': 'microphone-demo'});
    session = value['session_id'] as String;
    response = value['greeting'] as String;
    transcript = '';
    audio = await backend.socket('/ws/audio');
    audio!.listen(onAudio, onError: showError, onDone: () {
      Backend.native.invokeMethod('stop').catchError((Object _) => null);
      if (mounted) setState(() { recording = false; generating = false; message = 'Voice connection closed. Reconnect or start a new session.'; });
    });
    audio!.add(jsonEncode({'type': 'start', 'session_id': session}));
    await play(response);
    if (mounted) setState(() => message = 'Session started. Tap Record, speak, then Send voice.');
  });

  Future<void> play(String text) async {
    final wav = await backend.speech(text, language);
    if (mounted && !recording && session != null) await Backend.native.invokeMethod('play', {'wav': wav});
  }

  void onAudio(dynamic raw) async {
    final event = jsonDecode(raw as String) as Map<String, dynamic>;
    if (!mounted) return;
    switch (event['type']) {
      case 'endpoint':
        if (recording) {
          try { await Backend.native.invokeMethod('stopRecording'); }
          catch (e) { showError(e); }
        }
      case 'ready': setState(() { generating = false; message = event['message'] as String? ?? 'Ready to record'; });
      case 'transcript': setState(() { transcript = event['text'] as String; response = ''; });
      case 'token': setState(() => response += event['text'] as String);
      case 'done': setState(() => message = 'Reply generated • urgency: ${event['urgency']} • preparing speech');
      case 'audio':
        setState(() { generating = false; message = 'Voice turn: ${(event['end_to_end_seconds'] as num).toStringAsFixed(1)} seconds'; });
        try { if (!recording) await Backend.native.invokeMethod('play', {'wav': base64Decode(event['wav_base64'] as String)}); }
        catch(e) { showError(e); }
      case 'error': showError(event['message']);
    }
  }

  Future<void> record() => action(() async {
    if (session == null || audio == null) throw StateError('Start a session first');
    if (generating) throw StateError('Interrupt the previous reply first');
    await Backend.native.invokeMethod('startRecording', {'consent': consent});
    if (mounted) setState(() { recording = true; message = 'Recording • maximum 30 seconds'; });
  });

  Future<void> stopRecording() => action(() async {
    await Backend.native.invokeMethod('stopRecording');
  });

  Future<void> interrupt() async {
    recording = false;
    await Backend.native.invokeMethod('stop');
    audio?.add(jsonEncode({'type': 'interrupt'}));
    if (mounted) setState(() { generating = false; message = 'Interrupted. Ready for a new turn.'; });
  }

  Future<void> textTurn() => action(() async {
    if (session == null || input.text.trim().isEmpty) return;
    await Backend.native.invokeMethod('stop');
    setState(() { transcript = input.text.trim(); response = ''; generating = true; });
    input.clear();
    final stream = await backend.request('POST', '/chat/stream', {'session_id': session, 'text': transcript});
    await for (final line in stream.transform(utf8.decoder).transform(const LineSplitter())) {
      if (!mounted) return;
      final event = jsonDecode(line) as Map<String, dynamic>;
      if (event['type'] == 'token') setState(() => response += event['text'] as String);
      if (event['type'] == 'error') throw StateError(event['message'] as String);
      if (event['type'] == 'done') setState(() => message = 'Reply ready • ${event['urgency']}');
    }
    if (mounted) setState(() => generating = false);
    await play(response);
  });

  Future<void> finish() => action(() async {
    if (session == null) return;
    await interrupt();
    await audio?.close(); audio = null;
    final record = await backend.json('POST', '/conversation/end', {'session_id': session});
    session = null;
    consent = false;
    await refreshHistory();
    if (mounted) setState(() { message = 'Summary saved • ${record['summary']['urgency']}'; selected = 2; });
  });

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && backend.paired) {
      syncNativeConfig();
    } else if (state != AppLifecycleState.resumed) {
      recording = false;
      audio?.add(jsonEncode({'type': 'interrupt'}));
      Backend.native.invokeMethod('stop').catchError((Object _) => null);
    }
  }

  @override
  void dispose() {
    live = false;
    WidgetsBinding.instance.removeObserver(this);
    microphone?.cancel(); callSub?.cancel(); audio?.close(); events?.close(); backend.close();
    input.dispose(); caller.dispose(); greeting.dispose(); search.dispose();
    super.dispose();
  }

  Widget section(String title, List<Widget> children) => Card(child: Padding(padding: const EdgeInsets.all(16), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [Text(title, style: Theme.of(context).textTheme.titleLarge), const SizedBox(height: 12), ...children])));

  Widget dashboard() {
    final enabled = status?['enabled'] == true;
    final bridge = status?['bridge_connected'] == true;
    final preview = status?['greeting_preview'] as String? ?? '';
    return Column(children: [
      section("AI Call Assistant", [
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('AI Auto-Answer Calls'),
          subtitle: Text(enabled
            ? 'ON • Incoming calls auto-answer after ${answerDelaySeconds}s on speakerphone and trigger laptop AI'
            : 'OFF • Normal calls (manual answer only)'),
          value: enabled,
          onChanged: busy || status == null ? null : (value) => action(() async {
            if (!value && session != null) { await interrupt(); await audio?.close(); session = null; }
            await backend.json('POST', value ? '/assistant/enable' : '/assistant/disable');
            await refresh();
          }),
        ),
        const Divider(),
        Text('Default dialer role: ${dialerRoleHeld ? 'Held (ready)' : 'Not set (needed for auto-answer)'}'),
        if (!dialerRoleHeld) TextButton(
          onPressed: busy ? null : () => action(() async {
            await Backend.capabilities.invokeMethod('requestDialerRole');
          }),
          child: const Text('Set as default dialer'),
        ),
        Text('Laptop Acoustic Bridge: ${bridge ? 'Armed (--watch connected)' : 'Offline (start acoustic_bridge.py --watch)'}'),
        Text('Speech recognition: ${status?['speech']?['stt'] ?? 'Unknown'} (${status?['speech']?['stt_model'] ?? 'whisper'})'),
        Text('Speech output: ${status?['speech']?['tts'] ?? 'Unknown'} (neural voice)'),
        Text('Saved conversations: ${history.length} • urgent: ${history.where((r) => ['Urgent', 'Possible emergency'].contains(r['summary']['urgency'])).length}'),
        TextButton(onPressed: busy ? null : connect, child: const Text('Reconnect / synchronize')),
      ]),
      section('Quick Status (First Line)', [
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final item in kModes) ChoiceChip(
              label: Text(item),
              selected: mode == item,
              onSelected: busy || status == null ? null : (_) => setQuickMode(item),
            ),
          ],
        ),
        if (preview.isNotEmpty) ...[
          const SizedBox(height: 12),
          Text('First spoken line:', style: Theme.of(context).textTheme.labelMedium),
          const SizedBox(height: 4),
          SelectableText('"$preview"'),
        ],
      ]),
      section('System', [
        Text('Ollama loaded models: ${(system?['ollama_loaded_models'] as List? ?? []).map((m) => m['name']).join(', ')}'),
        if (system != null) Text('Backend memory available: ${((system!['memory_available'] as num)/1073741824).toStringAsFixed(1)} GiB'),
        TextButton(onPressed: () => Navigator.push(context, MaterialPageRoute<void>(builder: (_) => widget.diagnostics())), child: const Text('Open phone capability diagnostics')),
      ]),
    ]);
  }

  Widget voice() => section('Voice test — not a SIM call', [
    const Text('Keep the app open and USB connected. Speak after tapping Record. The phone microphone and speaker are used only for this prototype.'),
    const Text('Supports English, Hindi, Bengali, and Banglish. Check the transcript or type a test message if the room is noisy.'),
    TextField(controller: caller, enabled: session == null, decoration: const InputDecoration(labelText: 'Test caller name (optional)')),
    CheckboxListTile(contentPadding: EdgeInsets.zero, title: const Text('Everyone participating agrees to transcription and a saved summary.'), value: consent, onChanged: session != null ? null : (v) => setState(() => consent = v ?? false)),
    if (session == null) FilledButton(onPressed: busy || !consent || status?['enabled'] != true ? null : begin, child: const Text('Start consented session')),
    if (session != null) ...[
      Wrap(spacing: 8, runSpacing: 8, children: [
        FilledButton.icon(onPressed: busy || generating ? null : (recording ? stopRecording : record), icon: Icon(recording ? Icons.stop : Icons.mic), label: Text(recording ? 'Send voice' : 'Record')),
        OutlinedButton(onPressed: busy ? null : () => action(interrupt), child: const Text('Interrupt / stop audio')),
        OutlinedButton(onPressed: busy || recording || generating ? null : finish, child: const Text('End & save summary')),
      ]),
      TextField(controller: input, decoration: const InputDecoration(labelText: 'Or type a test message'), maxLines: 2),
      TextButton(onPressed: busy || recording || generating ? null : textTurn, child: const Text('Send text')),
    ],
    const SizedBox(height: 16),
    Text('You: $transcript'), const SizedBox(height: 12), SelectableText('Assistant: $response'),
  ]);

  Future<void> details(dynamic record) async {
    await backend.json('POST', '/calls/${record['id']}/read');
    if (!mounted) return;
    await showDialog<void>(context: context, builder: (context) => AlertDialog(title: Text(record['summary']['caller'] as String),
      content: SingleChildScrollView(child: SelectableText(const JsonEncoder.withIndent('  ').convert(record))),
      actions: [TextButton(onPressed: () { Clipboard.setData(ClipboardData(text: jsonEncode(record))); Navigator.pop(context); }, child: const Text('Copy export')), TextButton(onPressed: () => Navigator.pop(context), child: const Text('Close'))]));
    await refreshHistory();
  }

  Widget calls() => section('Conversation summaries', [
    TextField(controller: search, decoration: const InputDecoration(labelText: 'Search summaries'), onSubmitted: (_) => action(refreshHistory)),
    TextButton(onPressed: busy ? null : () => action(refreshHistory), child: const Text('Refresh')),
    if (history.isEmpty) const Text('No summaries yet. End a consented test session to save one.'),
    for (final record in history) ListTile(
      leading: Icon(record['read'] == true ? Icons.mark_email_read : Icons.mark_email_unread),
      title: Text('${record['summary']['caller']} • ${record['summary']['urgency']}'),
      subtitle: Text('${record['summary']['message']}\n${record['transport']}'), isThreeLine: true,
      onTap: () => action(() => details(record)),
      trailing: IconButton(icon: const Icon(Icons.delete_outline), onPressed: busy ? null : () => action(() async {
        await backend.json('DELETE', '/calls/${record['id']}'); await refreshHistory();
      }))),
  ]);

  Future<void> addContact() async {
    final name = TextEditingController(); final number = TextEditingController(); String policy = 'normal';
    final value = await showDialog<Map<String, String>>(context: context, builder: (context) => StatefulBuilder(builder: (context, update) => AlertDialog(
      title: const Text('Contact preference'), content: Column(mainAxisSize: MainAxisSize.min, children: [
        TextField(controller: name, decoration: const InputDecoration(labelText: 'Name')),
        TextField(controller: number, keyboardType: TextInputType.phone, decoration: const InputDecoration(labelText: 'Number')),
        DropdownButton<String>(value: policy, items: ['normal','priority','bypass','blocked'].map((v) => DropdownMenuItem(value:v, child:Text(v))).toList(), onChanged:(v)=>update(()=>policy=v!)),
      ]), actions: [TextButton(onPressed:()=>Navigator.pop(context), child:const Text('Cancel')), FilledButton(onPressed:()=>Navigator.pop(context, {'name':name.text,'number':number.text,'policy':policy}), child:const Text('Save'))])));
    name.dispose(); number.dispose();
    if (value != null) { await backend.json('POST','/contacts',value); await refresh(); }
  }

  Widget settings() => Column(children: [
    section('Availability', [
      DropdownButton<String>(isExpanded:true, value:mode, items:kModes.map((v)=>DropdownMenuItem(value:v,child:Text(v))).toList(), onChanged:(v)=>setState(()=>mode=v!)),
      Text('Expires after $minutes minutes'), Slider(value:minutes.toDouble(), min:5,max:240,divisions:47,label:'$minutes min',onChanged:(v)=>setState(()=>minutes=v.round())),
      TextField(controller:greeting, maxLength:400, decoration:const InputDecoration(labelText:'Custom greeting (optional)')),
      FilledButton(onPressed:busy?null:()=>action(() async { await backend.json('POST','/assistant/mode',{'name':mode,'duration_minutes':minutes,'greeting':greeting.text}); await refresh(); }),child:const Text('Save availability')),
    ]),
    section('Language, timing & privacy', [
      DropdownButton<String>(value:language,items:{'auto':'Automatic (English / Hindi / Bengali / Banglish)','en':'English','hi':'Hindi','bn':'Bengali'}.entries.map((e)=>DropdownMenuItem(value:e.key,child:Text(e.value))).toList(),onChanged:(v)=>setState(()=>language=v!)),
      Text('Auto-answer delay: $answerDelaySeconds seconds'),
      Slider(value:answerDelaySeconds.toDouble(), min:1, max:15, divisions:14, label:'${answerDelaySeconds}s', onChanged:(v)=>setState(()=>answerDelaySeconds=v.round())),
      SwitchListTile(title:const Text('Retain transcripts alongside summaries'),value:storeTranscripts,onChanged:(v)=>setState(()=>storeTranscripts=v)),
      DropdownButton<int>(value:retention,items:({1,7,30,90,retention}.toList()..sort()).map((v)=>DropdownMenuItem(value:v,child:Text('Keep history $v days'))).toList(),onChanged:(v)=>setState(()=>retention=v!)),
      FilledButton(onPressed:busy?null:()=>action(() async { await backend.json('POST','/assistant/settings',{'preferred_language':language,'retention_days':retention,'store_transcripts':storeTranscripts,'max_conversation_seconds':600,'answer_delay_seconds':answerDelaySeconds}); await refresh(); }),child:const Text('Save privacy & call settings')),
      TextButton(onPressed:busy?null:()=>action(() async {
        final yes=await showDialog<bool>(context:context,builder:(c)=>AlertDialog(title:const Text('Delete all saved history?'),actions:[TextButton(onPressed:()=>Navigator.pop(c,false),child:const Text('Cancel')),TextButton(onPressed:()=>Navigator.pop(c,true),child:const Text('Delete'))]));
        if(yes==true){await backend.json('DELETE','/calls');await refreshHistory();}
      }),child:const Text('Delete all history')),
      const Text('Raw audio is never saved. Exporting copies private data to your clipboard. Urgency flags are advisory.'),
    ]),
    section('Contact preferences', [
      const Text('Contacts marked "bypass" will never be auto-answered by the AI assistant.'),
      TextButton(onPressed:busy?null:()=>action(addContact),child:const Text('Add contact')),
      for(final c in contacts) ListTile(title:Text(c['name']),subtitle:Text('${c['number']} • ${c['policy']}'),trailing:IconButton(icon:const Icon(Icons.delete_outline),onPressed:()=>action(() async {await backend.json('DELETE','/contacts/${Uri.encodeComponent(c['number'])}');await refresh();}))),
    ]),
    section('Connection', [Text(backend.paired ? backend.url : 'Not paired'), const Text('USB: run scripts/pair_phone.py after reconnecting. Credentials are encrypted using Android Keystore.'),TextButton(onPressed:busy?null:connect,child:const Text('Reconnect'))]),
  ]);

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar:AppBar(title:const Text("Suman's Assistant")),
    bottomNavigationBar:NavigationBar(selectedIndex:selected,onDestinationSelected:(v)=>setState(()=>selected=v),destinations:const [
      NavigationDestination(icon:Icon(Icons.dashboard_outlined),label:'Dashboard'),NavigationDestination(icon:Icon(Icons.mic_none),label:'Voice test'),NavigationDestination(icon:Icon(Icons.history),label:'History'),NavigationDestination(icon:Icon(Icons.settings_outlined),label:'Settings')]),
    body:SafeArea(child:ListView(padding:const EdgeInsets.all(16),children:[
      if(busy||generating) const LinearProgressIndicator(),
      Padding(padding:const EdgeInsets.symmetric(vertical:8),child:Text(message)),
      [dashboard,voice,calls,settings][selected](),
    ])),
  );
}
