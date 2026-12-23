import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'package:flutter/services.dart';

class Backend {
  static const native = MethodChannel('suman/assistant');
  static const capabilities = MethodChannel('suman/capabilities');
  static final Stream<dynamic> callEvents = const EventChannel('suman/call_events').receiveBroadcastStream();
  HttpClient? _client;
  String _url = '';
  String _token = '';
  bool get paired => _client != null;
  String get url => _url;

  Future<void> load() async {
    final value = await native.invokeMethod<String>('configuration');
    if (value == null) throw StateError('Pair this phone using scripts/pair_phone.py while USB debugging is connected.');
    final config = jsonDecode(value) as Map<String, dynamic>;
    _url = config['url'] as String;
    if (Uri.parse(_url).scheme != 'https') throw StateError('HTTPS required');
    _token = config['token'] as String;
    final context = SecurityContext(withTrustedRoots: false);
    context.setTrustedCertificatesBytes(utf8.encode(config['certificate'] as String));
    _client?.close(force: true);
    _client = HttpClient(context: context)
      ..connectionTimeout = const Duration(seconds: 8)
      ..idleTimeout = const Duration(seconds: 2);
  }

  Future<HttpClientResponse> request(String method, String path, [Object? body]) async {
    if (_client == null) throw StateError('Backend not paired');
    final request = await _client!.openUrl(method, Uri.parse('$_url$path'));
    // USB forwarding/backend restarts can invalidate pooled keep-alive sockets.
    // Independent authenticated TLS requests avoid replaying a possibly applied POST.
    request.persistentConnection = false;
    request.headers.set('Authorization', 'Bearer $_token');
    if (body != null) {
      request.headers.contentType = ContentType.json;
      request.write(jsonEncode(body));
    }
    final response = await request.close().timeout(const Duration(seconds: 200));
    if (response.statusCode >= 400) {
      final detail = await response.transform(utf8.decoder).join();
      throw HttpException('Backend ${response.statusCode}: $detail');
    }
    return response;
  }

  Future<dynamic> json(String method, String path, [Object? body]) async =>
      jsonDecode(await (await request(method, path, body)).transform(utf8.decoder).join());

  Future<Uint8List> speech(String text, String language) async {
    final response = await request('POST', '/speech/synthesize', {'text': text, 'language': language});
    final bytes = BytesBuilder();
    await for (final chunk in response) { bytes.add(chunk); }
    return bytes.takeBytes();
  }

  Future<WebSocket> socket(String path) async {
    if (_client == null) throw StateError('Backend not paired');
    return WebSocket.connect('${_url.replaceFirst('https:', 'wss:')}$path',
      headers: {'Authorization': 'Bearer $_token'}, customClient: _client).timeout(const Duration(seconds: 10));
  }

  void close() { _client?.close(force: true); _client = null; }
}
