Pod::Spec.new do |s|
  s.name = 'live_talk_ios'
  s.version = '0.1.0'
  s.summary = 'LiveTalk audio bridge for Flutter'
  s.homepage = 'https://github.com/MediaBox-AUIKits/AUIAICall'
  s.author = 'Duxue'
  s.license = { :type => 'Proprietary' }
  s.source = { :path => '.' }
  s.source_files = 'Classes/**/*.swift'
  s.platform = :ios, '15.0'
  s.swift_version = '5.0'
  s.static_framework = true
  s.dependency 'Flutter'
  s.dependency 'ARTCAICallKit', '2.11.0'
  s.dependency 'AliVCSDK_ARTC', '7.10.0'
end
