"""LIVE_VOICE and the voice-sample command (jarvis/livevoices.py). No network, no speakers: the sampler and player are faked."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from jarvis import config, doctor, livevoices


class Types:
    """Records what the SDK would be asked for."""
    SpeechConfig = staticmethod(lambda voice_config: ("speech", voice_config))
    VoiceConfig = staticmethod(lambda prebuilt_voice_config: ("voice", prebuilt_voice_config))
    PrebuiltVoiceConfig = staticmethod(lambda voice_name: ("prebuilt", voice_name))


class VoiceTests(unittest.TestCase):
    def test_voice_list_has_30_core_voices_with_both_genders(self):
        self.assertEqual(len(livevoices.CORE), 30)
        self.assertEqual(len(livevoices.EXTENDED), 40)
        genders = set(livevoices.CORE.values())
        self.assertEqual(genders, {"male", "female"})
        self.assertEqual(livevoices.CORE["Kore"], "female")
        self.assertEqual(livevoices.CORE["Puck"], "male")

    def test_default_keeps_the_current_voice(self):
        self.assertEqual(config.LIVE_VOICE, "")  # nothing chosen = nothing changes
        self.assertIsNone(livevoices.speech_config(Types, ""))
        self.assertIsNone(livevoices.speech_config(Types, "NotAVoice"))

    def test_a_chosen_voice_reaches_the_live_config(self):
        self.assertEqual(livevoices.speech_config(Types, "kore"), ("speech", ("voice", ("prebuilt", "Kore"))))

    def test_live_config_gets_speech_config_only_when_a_voice_is_set(self):
        from jarvis import live
        seen = {}

        class T:
            def __getattr__(self, name):
                return lambda **kw: seen.setdefault(name, kw) and NS(**kw)
            MediaResolution = NS(MEDIA_RESOLUTION_LOW="low")
            SpeechConfig, VoiceConfig, PrebuiltVoiceConfig = (staticmethod(Types.SpeechConfig), staticmethod(Types.VoiceConfig), staticmethod(Types.PrebuiltVoiceConfig))

        with mock.patch.object(config, "LIVE_VOICE", ""):
            seen.clear()
            live.live_config(T(), tools=[])
            self.assertNotIn("speech_config", seen["LiveConnectConfig"])
        with mock.patch.object(config, "LIVE_VOICE", "Puck"):
            seen.clear()
            live.live_config(T(), tools=[])
            self.assertEqual(seen["LiveConnectConfig"]["speech_config"], ("speech", ("voice", ("prebuilt", "Puck"))))

    def test_pick_filters_by_gender_and_name(self):
        women = livevoices.pick(gender="female")
        self.assertTrue(women and all(livevoices.CORE[v] == "female" for v in women))
        self.assertEqual(livevoices.pick(names="kore, PUCK"), ["Kore", "Puck"])
        with self.assertRaises(ValueError):
            livevoices.pick(names="Kore,Nope")

    def test_samples_play_in_order_and_a_failure_is_skipped(self):
        played, said = [], []

        def sampler(voice):
            if voice == "Puck":
                raise RuntimeError("boom")
            return b"\x01\x00" * 10

        got = livevoices.run(names="Kore,Puck,Fenrir", out=said.append, sampler=sampler, player=played.append)
        self.assertEqual(got, ["Kore", "Fenrir"])
        self.assertEqual(len(played), 2)
        self.assertTrue(any("skipped" in line for line in said))
        self.assertTrue(any("Gemini default (unchanged)" in line for line in said))

    def test_sample_asks_for_audio_in_that_voice(self):
        sent = {}

        class Session:
            async def send_realtime_input(self, text=None):
                sent["text"] = text

            async def receive(self):
                yield NS(data=b"ab", server_content=None)
                yield NS(data=b"cd", server_content=NS(turn_complete=True))

        class CM:
            async def __aenter__(self):
                return Session()

            async def __aexit__(self, *a):
                return False

        client = NS(aio=NS(live=NS(connect=lambda model, config: sent.update(model=model, config=config) or CM())))
        T = NS(LiveConnectConfig=lambda **kw: kw, SpeechConfig=Types.SpeechConfig, VoiceConfig=Types.VoiceConfig, PrebuiltVoiceConfig=Types.PrebuiltVoiceConfig)
        import asyncio
        pcm = asyncio.run(livevoices.sample_pcm(client, T, "m", "Kore"))
        self.assertEqual(pcm, b"abcd")
        self.assertIn("Kore", sent["text"])
        self.assertEqual(sent["config"]["speech_config"], ("speech", ("voice", ("prebuilt", "Kore"))))

    def test_set_voice_writes_env_and_keeps_other_lines(self):
        env = Path(tempfile.mkdtemp()) / ".env"
        env.write_text("GEMINI_API_KEY=abc\nLIVE_VOICE=Puck\nLIVE=1\n")
        self.assertEqual(livevoices.set_voice("kore", env), "Kore")
        self.assertEqual(env.read_text().splitlines(), ["GEMINI_API_KEY=abc", "LIVE=1", "LIVE_VOICE=Kore"])
        with self.assertRaises(ValueError):
            livevoices.set_voice("nope", env)

    def test_doctor_warns_on_an_unknown_voice_only(self):
        with mock.patch.object(config, "LIVE_VOICE", "Nope"):
            self.assertEqual([lvl for lvl, *_ in doctor._live_voice()], ["WARN"])
        with mock.patch.object(config, "LIVE_VOICE", "Kore"):
            self.assertEqual(list(doctor._live_voice()), [])
        with mock.patch.object(config, "LIVE_VOICE", ""):
            self.assertEqual(list(doctor._live_voice()), [])


if __name__ == "__main__":
    unittest.main()
