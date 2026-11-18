"""Exact weather units, protected lineage and atomic/current graph safeguards."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from fractions import Fraction
import io
import json
from pathlib import Path
import tempfile
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import SimpleTestCase, TestCase, TransactionTestCase

from gridforecast import weather_proxies as proxies
from gridforecast import weather_selection as review
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.ingestion.noaa_import import import_slice
from gridforecast.ingestion.noaa_psv import DEFAULT_DIRECTORY, END, START, STATIONS, identity, json_bytes
from gridforecast.models import (
    Authority, AuthorityHour, AuthorityWeatherHour, ImportRun, SelectionDecision, SourceRecord,
    StationHour, WeatherContributor, WeatherObservation, WeatherProxyDefinition,
    WeatherProxyMembership, WeatherProxyRun, WeatherSelectionDecision, WeatherStation,
)
from gridforecast.tests.test_noaa_import import Fixtures


class ExactProxyTests(SimpleTestCase):
    def test_zero_one_two_three_station_values_and_exact_thirds(self):
        for values, numerator, denominator in (([], None, None), ([278], None, None),
                ([278,228],506,20), ([278,228,278],784,30), ([100,-100],0,20), ([-100,-200,-300],-600,30)):
            with self.subTest(values=values):
                result = proxies.proxy_value(values)
                self.assertEqual(result["contributor_count"],len(values))
                self.assertEqual((result["temperature_numerator"],result["temperature_denominator"]),(numerator,denominator))
                self.assertEqual(result["exclusion_reason"],"" if denominator else "insufficient_primaries")
        self.assertEqual(Fraction(784,30),Fraction(392,15))

    def test_unreviewed_units_or_out_of_range_values_are_rejected(self):
        for values in ([27.8,22.8], [None], [True,0], [-901,0], [601,0], [0,0,0,0]):
            with self.subTest(values=values):
                with self.assertRaises(proxies.WeatherProxyError): proxies.proxy_value(values)


class DefinitionClockTests(TestCase):
    def test_fall_back_local_hours_remain_distinct_canonical_utc_points(self):
        authority = Authority.objects.create(code="SWPP",name="Synthetic clock",operating_clock="America/Chicago")
        central = ZoneInfo("America/Chicago")
        first = datetime(2025,11,2,1,tzinfo=central,fold=0)
        second = datetime(2025,11,2,1,tzinfo=central,fold=1)
        config = {"version":"synthetic-clock","scope":{"authority":"SWPP",
            "start_utc":first.astimezone(UTC).isoformat().replace('+00:00','Z'),
            "end_exclusive_utc":second.astimezone(UTC).isoformat().replace('+00:00','Z')},
            "primary_count":3,"minimum_stations":2}
        definition = WeatherProxyDefinition(authority=authority,version="synthetic-clock",start_utc=first,end_utc=second,
            primary_count=3,minimum_stations=2,configuration=config,configuration_sha256=configuration_identity(config)[1])
        definition.full_clean();definition.save();definition.refresh_from_db()
        self.assertEqual(definition.end_utc-definition.start_utc,timedelta(hours=1))
        self.assertEqual(definition.start_utc.hour,6)
        self.assertEqual(definition.end_utc.hour,7)


class ProxyFixtures(Fixtures):
    def prepare(self, overrides=None, *, approve=True):
        if overrides is not None:self.make_inputs(overrides)
        self.build();self.run_import()
        authority = Authority.objects.create(code="SWPP",name="Synthetic proxy spine",operating_clock="America/Chicago")
        AuthorityHour.objects.bulk_create([AuthorityHour(authority=authority,interval_start_utc=START+timedelta(hours=i)) for i in range(168)])
        if approve:
            path=self.directory/'review.json';result=review.export_review(path,directory=self.package)
            review.apply_review(path,reviewed_sha256=result['sha256'],reviewer="Synthetic proxy test",reason="Isolated synthetic approval",directory=self.package)

    def derive(self):
        return proxies.build_weather_proxies(directory=self.package)

    def current(self):
        return proxies.current_weather_proxy_run(directory=self.package)

    def graph(self):
        return {m.__name__:list(m.objects.order_by('pk').values()) for m in (
            WeatherProxyDefinition,WeatherProxyMembership,WeatherProxyRun,StationHour,AuthorityWeatherHour,WeatherContributor)}


class WeatherProxyTests(ProxyFixtures,TransactionTestCase):
    def setUp(self):
        super().setUp();self.prepare()

    def test_build_exact_graph_reuse_and_current_read_are_side_effect_free(self):
        prior={m.__name__:list(m.objects.order_by('pk').values()) for m in (SourceRecord,ImportRun,WeatherObservation,WeatherSelectionDecision,SelectionDecision)}
        result=self.derive();self.assertFalse(result['reused'])
        self.assertEqual((WeatherProxyDefinition.objects.count(),WeatherProxyMembership.objects.count(),WeatherProxyRun.objects.count()),(1,3,1))
        self.assertEqual((StationHour.objects.count(),AuthorityWeatherHour.objects.count(),WeatherContributor.objects.count()),(504,168,3))
        self.assertEqual(result['summary']['selected_station_hours'],3)
        self.assertEqual(result['summary']['excluded_station_hours'],501)
        self.assertEqual(result['summary']['usable_authority_hours'],1)
        self.assertTrue(result['summary']['annual_monthly_gates_not_evaluated'])
        first=self.graph()
        writes=[]
        def record_writes(execute,sql,params,many,context):
            verb=sql.lstrip().split()[0].upper()
            if verb in ('INSERT','UPDATE','DELETE'):writes.append(verb)
            return execute(sql,params,many,context)
        with connection.execute_wrapper(record_writes):
            self.assertTrue(self.derive()['reused'])
            current,reason=self.current()
        self.assertEqual(reason,'current');self.assertEqual(current.pk,result['run_id'])
        self.assertEqual(writes,[])
        self.assertEqual(first,self.graph())
        self.assertEqual(prior,{m.__name__:list(m.objects.order_by('pk').values()) for m in (SourceRecord,ImportRun,WeatherObservation,WeatherSelectionDecision,SelectionDecision)})

    def test_current_lookup_before_build_does_not_create_mapping(self):
        self.assertEqual(self.current(),(None,'not_built'))
        self.assertEqual(WeatherProxyDefinition.objects.count(),0)

    def test_current_lookup_rejects_package_resealed_after_preparation(self):
        self.derive()
        self.assertEqual(self.current()[1], "current")
        extract = "KOKC.psv.gz"
        changed = (self.package / extract).read_bytes() + b"changed source bytes"
        self.reseal(extract, changed)
        manifest_name = "KOKC.records.json"
        manifest = json.loads((self.package / manifest_name).read_bytes())
        manifest["extract"]["stored"] = identity(changed)
        self.reseal(manifest_name, json_bytes(manifest))
        self.assertEqual(self.current(), (None, "source_evidence_unverifiable"))

    def test_current_lookup_rechecks_raw_payload_and_orphan_membership(self):
        self.derive()
        self.assertEqual(self.current()[1], "current")
        record = WeatherObservation.objects.first().source_record
        before = self.graph()
        raw = {**record.raw_payload, "Station_name": "Changed after review"}
        SourceRecord.objects.filter(pk=record.pk).update(raw_payload=raw)
        self.assertEqual(self.current(), (None, "stale_review"))
        SourceRecord.objects.filter(pk=record.pk).update(raw_payload=record.raw_payload)
        self.assertEqual(self.current()[1], "current")
        SourceRecord.objects.create(import_run=record.import_run, locator="synthetic-orphan", raw_payload={})
        self.assertEqual(self.current(), (None, "source_evidence_unverifiable"))
        self.assertEqual(before, self.graph())

    def test_missing_or_unresolved_review_prevents_any_graph_writes(self):
        station=WeatherStation.objects.get(ghcnh_id=STATIONS['KOKC'])
        evidence=review.evidence_snapshot(station=station,interval_start_utc=START,directory=self.package)
        review.record_decision(station=station,interval_start_utc=START,reviewed_evidence=evidence,outcome='unresolved',
            reviewer='Synthetic unresolved',reason='Test unresolved review',directory=self.package)
        with self.assertRaises(proxies.WeatherProxyError) as error:self.derive()
        self.assertEqual(error.exception.code,'unresolved_review')
        self.assertEqual(self.current(),(None,'unresolved_review'))
        self.assertEqual(WeatherProxyDefinition.objects.count(),0)

    def test_failed_import_or_missing_spine_stops_without_repair(self):
        run=WeatherObservation.objects.first().source_record.import_run
        ImportRun.objects.filter(pk=run.pk).update(status='failed')
        with self.assertRaises(proxies.WeatherProxyError):self.derive()
        self.assertEqual(WeatherProxyRun.objects.count(),0)
        ImportRun.objects.filter(pk=run.pk).update(status='succeeded')
        AuthorityHour.objects.filter(interval_start_utc=END-timedelta(hours=1)).update(interval_start_utc=END)
        with self.assertRaises(proxies.WeatherProxyError):self.derive()
        self.assertEqual(AuthorityHour.objects.count(),168)

    def test_equal_additional_candidate_makes_current_review_unusable(self):
        self.derive();before=self.graph()
        old=WeatherObservation.objects.first();old_run=old.source_record.import_run
        config=deepcopy(old_run.configuration);config['record_manifest_sha256']='e'*64
        now=old_run.finished_at
        run=ImportRun.objects.create(artifact=old_run.artifact,parser_name=old_run.parser_name,parser_version=old_run.parser_version,
            configuration=config,configuration_sha256=configuration_identity(config)[1],status='succeeded',started_at=now,finished_at=now,record_count=1)
        record=SourceRecord.objects.create(import_run=run,locator=old.source_record.locator,
            raw_payload=old.source_record.raw_payload,original_locator=old.source_record.original_locator)
        WeatherObservation.objects.create(station=old.station,source_record=record,observed_at_utc=old.observed_at_utc,
            report_type=old.report_type,source_code=old.source_code,source_station_id=old.source_station_id,temperature_tenths_c=old.temperature_tenths_c)
        self.assertEqual(self.current(),(None,'stale_review'))
        with self.assertRaises(proxies.WeatherProxyError):self.derive()
        self.assertEqual(before,self.graph())

    def test_new_explicit_review_creates_a_separate_run_and_preserves_old_graph(self):
        first=self.derive();old_run=WeatherProxyRun.objects.get(pk=first['run_id'])
        old_input=deepcopy(old_run.input_evidence);old_slots=list(StationHour.objects.filter(run=old_run).order_by('pk').values())
        station=WeatherStation.objects.get(ghcnh_id=STATIONS['KOKC']);evidence=review.evidence_snapshot(station=station,interval_start_utc=START,directory=self.package)
        review.record_decision(station=station,interval_start_utc=START,reviewed_evidence=evidence,outcome='selected',
            candidate=WeatherObservation.objects.get(pk=evidence['proposed_candidate_id']),reviewer='Synthetic later review',reason='Reviewed again',directory=self.package)
        self.assertEqual(self.current(),(None,'stale_run'))
        second=self.derive();self.assertFalse(second['reused']);self.assertNotEqual(first['run_id'],second['run_id'])
        self.assertEqual(WeatherProxyRun.objects.count(),2)
        old_run.refresh_from_db();self.assertEqual(old_run.input_evidence,old_input)
        self.assertEqual(old_slots,list(StationHour.objects.filter(run=old_run).order_by('pk').values()))
        run,status=self.current();self.assertEqual((run.pk,status),(second['run_id'],'current'))
        self.assertEqual(AuthorityWeatherHour.objects.filter(run=run).count(),168)
        self.assertEqual(AuthorityWeatherHour.objects.count(),336)

    def test_corrupt_definition_member_run_slot_result_or_weight_stops_without_repair(self):
        self.derive()
        cases=[(WeatherProxyDefinition.objects.get(),{'primary_count':2}),
            (WeatherProxyMembership.objects.first(),{'fixed_weight_units':2}),
            (WeatherProxyRun.objects.get(),{'summary':{'corrupt':'summary'}}),
            (StationHour.objects.filter(outcome='selected').first(),{'review_decision_id':WeatherSelectionDecision.objects.filter(outcome='excluded').first().pk}),
            (AuthorityWeatherHour.objects.filter(contributor_count=3).get(),{'temperature_numerator':123}),
            (WeatherContributor.objects.first(),{'effective_weight_denominator':2})]
        for row,changes in cases:
            with self.subTest(model=type(row).__name__):
                old={k:getattr(row,k) for k in changes};type(row).objects.filter(pk=row.pk).update(**changes)
                bad=self.graph()
                with self.assertRaises(proxies.WeatherProxyError):self.derive()
                self.assertIsNone(self.current()[0]);self.assertEqual(bad,self.graph())
                type(row).objects.filter(pk=row.pk).update(**old)
        self.assertTrue(self.derive()['reused'])

    def test_missing_or_extra_graph_rows_are_not_recreated(self):
        self.derive()
        member=WeatherProxyMembership.objects.first();old=member.ordinal
        WeatherProxyMembership.objects.filter(pk=member.pk).update(ordinal=99)
        before=self.graph()
        with self.assertRaises(proxies.WeatherProxyError):self.derive()
        self.assertEqual(before,self.graph())
        WeatherProxyMembership.objects.filter(pk=member.pk).update(ordinal=old)
        # Retain a detached synthetic station slot as foreign evidence rather than
        # deleting source rows; a missing expected key must be detected.
        row=StationHour.objects.filter(outcome='excluded').first()
        foreign=WeatherStation.objects.create(ghcnh_id='SYNTHETIC-NOT-A-PRIMARY')
        StationHour.objects.filter(pk=row.pk).update(station=foreign)
        with self.assertRaises(proxies.WeatherProxyError):self.derive()
        self.assertEqual(StationHour.objects.count(),504)

    def test_later_creation_failure_rolls_back_definition_run_and_all_rows(self):
        save=proxies._save;calls=0
        def fail_later(instance):
            nonlocal calls
            calls+=1
            if isinstance(instance,StationHour) and calls>8:raise proxies.WeatherProxyError('synthetic_failure','Synthetic later slot failure')
            return save(instance)
        with patch.object(proxies,'_save',side_effect=fail_later):
            with self.assertRaises(proxies.WeatherProxyError):self.derive()
        self.assertTrue(all(not rows for rows in self.graph().values()))
        self.assertEqual(WeatherSelectionDecision.objects.count(),504)

    def test_missing_contributor_and_extra_station_slot_are_not_repaired(self):
        self.derive()
        contributor=WeatherContributor.objects.first()
        saved={f.attname:getattr(contributor,f.attname) for f in contributor._meta.concrete_fields}
        # Delete derived synthetic test evidence only, in the isolated database.
        contributor.delete();before=self.graph()
        with self.assertRaises(proxies.WeatherProxyError):self.derive()
        self.assertEqual(before,self.graph())
        WeatherContributor.objects.create(**saved)
        foreign=WeatherStation.objects.create(ghcnh_id='SYNTHETIC-EXTRA-PRIMARY')
        slot=StationHour.objects.filter(outcome='excluded').first()
        StationHour.objects.create(run=slot.run,station=foreign,authority_hour=slot.authority_hour,
            review_decision=slot.review_decision,outcome='excluded',exclusion_reasons=['synthetic_extra'])
        before=self.graph()
        with self.assertRaises(proxies.WeatherProxyError):self.derive()
        self.assertEqual(before,self.graph());self.assertEqual(StationHour.objects.count(),505)

    def test_changed_definition_version_cannot_fall_back_to_old_results(self):
        self.derive();before=self.graph()
        with patch.object(proxies,'VERSION','synthetic-next-definition-version'):
            self.assertEqual(self.current(),(None,'not_built'))
        self.assertEqual(before,self.graph())

    def test_changed_input_during_build_rolls_back_derived_graph(self):
        prepare=proxies._prepare;calls=0
        def changed(directory):
            nonlocal calls
            calls+=1;result=prepare(directory)
            if calls==2:result['report']['entries'][0]['latest_decision']['reviewer']='Synthetic changed reviewer'
            return result
        with patch.object(proxies,'_prepare',side_effect=changed):
            with self.assertRaises(proxies.WeatherProxyError) as error:self.derive()
        self.assertEqual(error.exception.code,'changed_during_build')
        self.assertTrue(all(not rows for rows in self.graph().values()))

    def test_outer_transaction_is_rejected_before_any_write(self):
        with transaction.atomic():
            with self.assertRaises(proxies.WeatherProxyError) as error:self.derive()
        self.assertEqual(error.exception.code,'outer_transaction')
        self.assertEqual(WeatherProxyDefinition.objects.count(),0)

    def test_models_reject_immutable_cross_authority_scope_and_mapping_changes(self):
        self.derive()
        examples=[(WeatherProxyDefinition.objects.get(),'version','changed'),
            (WeatherProxyMembership.objects.first(),'mapping_evidence',{}),
            (WeatherProxyRun.objects.get(),'input_sha256','f'*64),
            (StationHour.objects.first(),'exclusion_reasons',['changed']),
            (AuthorityWeatherHour.objects.first(),'temperature_denominator',1),
            (WeatherContributor.objects.first(),'effective_weight_denominator',1)]
        for row,field,value in examples:
            with self.subTest(model=type(row).__name__):
                setattr(row,field,value)
                with self.assertRaises(ValidationError):row.full_clean()
        row=StationHour.objects.filter(outcome='selected').first()
        miso=Authority.objects.create(code='MISO',name='Synthetic other authority',operating_clock='UTC-05:00')
        other=AuthorityHour.objects.create(authority=miso,interval_start_utc=START)
        row.authority_hour=other
        with self.assertRaises(ValidationError):row.full_clean()
        row.authority_hour=AuthorityHour.objects.get(authority__code='SWPP',interval_start_utc=START)
        row.candidate=WeatherObservation.objects.exclude(station=row.station).first()
        with self.assertRaises(ValidationError):row.full_clean()

    def test_database_keys_shapes_and_protected_references(self):
        self.derive()
        rows=[WeatherProxyMembership.objects.first(),WeatherProxyRun.objects.get(),StationHour.objects.first(),AuthorityWeatherHour.objects.first(),WeatherContributor.objects.first()]
        for row in rows:
            with self.subTest(model=type(row).__name__):
                fields={f.attname:getattr(row,f.attname) for f in row._meta.concrete_fields if not f.primary_key}
                with self.assertRaises(IntegrityError),transaction.atomic():type(row).objects.create(**fields)
        with self.assertRaises(ProtectedError):WeatherProxyDefinition.objects.get().delete()
        with self.assertRaises(ProtectedError):WeatherProxyRun.objects.get().delete()
        with self.assertRaises(ProtectedError):StationHour.objects.filter(outcome='selected').first().delete()
        definition=WeatherProxyDefinition.objects.get()
        for changes in ({'minimum_stations':4},{'primary_count':0},{'end_utc':START}):
            with self.assertRaises(IntegrityError),transaction.atomic():WeatherProxyDefinition.objects.filter(pk=definition.pk).update(**changes)
        members=list(WeatherProxyMembership.objects.order_by('ordinal'))
        for changes in ({'ordinal':0},{'fixed_weight_units':0},{'ordinal':members[0].ordinal},{'icao':members[0].icao}):
            with self.assertRaises(IntegrityError),transaction.atomic():WeatherProxyMembership.objects.filter(pk=members[1].pk).update(**changes)
        excluded=StationHour.objects.filter(outcome='excluded').first()
        with self.assertRaises(IntegrityError),transaction.atomic():StationHour.objects.filter(pk=excluded.pk).update(outcome='selected')
        value=AuthorityWeatherHour.objects.filter(contributor_count=3).get()
        for changes in ({'temperature_denominator':None},{'contributor_count':4},{'temperature_denominator':0}):
            with self.assertRaises(IntegrityError),transaction.atomic():AuthorityWeatherHour.objects.filter(pk=value.pk).update(**changes)
        contribution=WeatherContributor.objects.first()
        with self.assertRaises(IntegrityError),transaction.atomic():WeatherContributor.objects.filter(pk=contribution.pk).update(effective_weight_numerator=None)

    def test_command_build_reuse_and_explicit_failure_messages(self):
        output=io.StringIO();call_command('build_weather_proxies',package_dir=str(self.package),stdout=output)
        self.assertFalse(json.loads(output.getvalue())['reused'])
        output=io.StringIO();call_command('build_weather_proxies',package_dir=str(self.package),stdout=output)
        self.assertTrue(json.loads(output.getvalue())['reused'])
        with self.assertRaises(CommandError):call_command('build_weather_proxies',package_dir=str(self.directory/'absent'),stdout=io.StringIO())


class SparseWeatherProxyTests(ProxyFixtures,TransactionTestCase):
    def test_two_primaries_renormalize_half_weights_and_preserve_true_zero(self):
        self.prepare({'KOKC':[{'temperature':'10.0'}],'KICT':[{'temperature':'-10.0'}],'KOMA':[{'temperature_Quality_Code':'7'}]})
        result=self.derive();hour=AuthorityWeatherHour.objects.get(authority_hour__interval_start_utc=START)
        self.assertEqual((hour.contributor_count,hour.temperature_numerator,hour.temperature_denominator,hour.temperature_c),(2,0,20,Fraction(0)))
        self.assertEqual(result['summary']['renormalized_hours'],1)
        self.assertEqual(list(WeatherContributor.objects.filter(authority_weather_hour=hour).values_list('effective_weight_numerator','effective_weight_denominator')),[(1,2),(1,2)])

    def test_one_primary_retains_contributor_with_null_weights_and_temperature(self):
        self.prepare({'KOKC':[{}],'KICT':[],'KOMA':[{'temperature_Report_Type':'FM12'}]})
        result=self.derive();hour=AuthorityWeatherHour.objects.get(authority_hour__interval_start_utc=START)
        self.assertEqual((hour.contributor_count,hour.temperature_numerator,hour.temperature_denominator,hour.temperature_c),(1,None,None,None))
        self.assertEqual(hour.exclusion_reason,'insufficient_primaries')
        contributor=WeatherContributor.objects.get(authority_weather_hour=hour)
        self.assertEqual((contributor.effective_weight_numerator,contributor.effective_weight_denominator),(None,None))
        self.assertEqual(result['summary']['usable_authority_hours'],0)
        self.assertIsNotNone(contributor.station_hour.candidate.observed_at_utc)

    def test_all_missing_inputs_produce_explicit_slots_and_no_contributors(self):
        self.prepare({'KOKC':[],'KICT':[],'KOMA':[]})
        result=self.derive()
        self.assertEqual((StationHour.objects.count(),AuthorityWeatherHour.objects.count(),WeatherContributor.objects.count()),(504,168,0))
        self.assertEqual(result['summary']['missing_authority_hours'],168)
        self.assertEqual(result['summary']['raw_report_count'],0)
        self.assertFalse(AuthorityWeatherHour.objects.exclude(temperature_numerator=None).exists())

    def test_raw_import_without_any_reviews_cannot_create_a_definition(self):
        self.prepare(approve=False)
        self.assertEqual(self.current(),(None,'missing_review'))
        with self.assertRaises(proxies.WeatherProxyError):self.derive()
        self.assertEqual(WeatherProxyDefinition.objects.count(),0)


class AuthenticWeatherProxyTests(TransactionTestCase):
    def test_authentic_source_review_proxy_anchor_full_graph_and_reuse(self):
        """Authentic weather, synthetic test-only approvals; ordinary DB untouched."""
        import_slice(settings.BASE_DIR/DEFAULT_DIRECTORY,base_dir=settings.BASE_DIR)
        authority=Authority.objects.create(code='SWPP',name='Authentic proxy test spine',operating_clock='America/Chicago')
        AuthorityHour.objects.bulk_create([AuthorityHour(authority=authority,interval_start_utc=START+timedelta(hours=i)) for i in range(168)])
        with tempfile.TemporaryDirectory(prefix='gridforecast-proxy-authentic-') as directory:
            path=Path(directory)/'review.json';report=review.export_review(path)
            review.apply_review(path,reviewed_sha256=report['sha256'],reviewer='Synthetic proxy acceptance',reason='Isolated test approval')
            first=proxies.build_weather_proxies()
            self.assertEqual(first['summary']['selected_station_hours'],504)
            self.assertEqual(first['summary']['usable_authority_hours'],168)
            self.assertEqual(first['summary']['renormalized_hours'],0)
            run=WeatherProxyRun.objects.get(pk=first['run_id'])
            anchor=AuthorityWeatherHour.objects.get(run=run,authority_hour__interval_start_utc=START)
            self.assertEqual((anchor.temperature_numerator,anchor.temperature_denominator,anchor.temperature_c),(784,30,Fraction(392,15)))
            contributors=WeatherContributor.objects.filter(authority_weather_hour=anchor).select_related('station_hour__candidate__source_record','station_hour__station')
            expected={STATIONS['KOKC']:(278,52,'7026'),STATIONS['KICT']:(228,53,'6869'),STATIONS['KOMA']:(278,52,'6616')}
            for c in contributors:
                candidate=c.station_hour.candidate
                self.assertEqual((candidate.temperature_tenths_c,candidate.observed_at_utc.minute,candidate.source_record.original_locator['parent_record']),expected[c.station_hour.station.ghcnh_id])
                self.assertEqual((c.effective_weight_numerator,c.effective_weight_denominator),(1,3))
            before={m.__name__:list(m.objects.order_by('pk').values()) for m in (WeatherProxyDefinition,WeatherProxyMembership,WeatherProxyRun,StationHour,AuthorityWeatherHour,WeatherContributor)}
            replay=proxies.build_weather_proxies();self.assertTrue(replay['reused']);self.assertEqual(replay['run_id'],run.pk)
            self.assertEqual(before,{m.__name__:list(m.objects.order_by('pk').values()) for m in (WeatherProxyDefinition,WeatherProxyMembership,WeatherProxyRun,StationHour,AuthorityWeatherHour,WeatherContributor)})
            self.assertEqual(WeatherContributor.objects.count(),504)
