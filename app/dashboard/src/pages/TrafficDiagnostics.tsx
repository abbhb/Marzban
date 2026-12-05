import {
  Alert, AlertIcon, Box, Button, Flex, FormControl, FormLabel, Heading, HStack, Icon, Input,
  Select, SimpleGrid, Stack, Text, useDisclosure,
} from "@chakra-ui/react";
import { ArrowDownTrayIcon, FolderOpenIcon } from "@heroicons/react/24/outline";
import { AdminShell } from "components/AdminShell";
import { Footer } from "components/Footer";
import { useDeferredValue, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { getAuthToken } from "utils/authStorage";
import { ArchivePicker, archiveUrl } from "./traffic/ArchivePicker";
import type { ArchiveReference } from "./traffic/ArchivePicker";
import type { ArchiveInput, WorkerResults } from "./traffic/archive.worker";
import { emptyFilters, outcomes, PAGE_SIZE, sorts } from "./traffic/records";
import type { AppId, Connection, DatasetSummary, Filters, Outcome } from "./traffic/records";
import { TrafficDetail, TrafficResults } from "./traffic/TrafficResults";
import { useTrafficWorker } from "./traffic/useTrafficWorker";

const panel = { bg: "surface.toolbar", borderWidth: "1px", borderColor: "border.subtle", borderRadius: "2xl" };
const initialResults = { rows: [], total: 0, page: 0 };
const fieldName = (key: keyof Filters) => `traffic-filter-${key}`;
type SelectField = "identity" | "node" | "app" | "network" | "outcome" | "sort";

export function TrafficDiagnostics() {
  const { t, i18n } = useTranslation();
  const callWorker = useTrafficWorker();
  const input = useRef<HTMLInputElement>(null);
  const picker = useDisclosure();
  const [summary, setSummary] = useState<DatasetSummary>();
  const [filters, setFilters] = useState(emptyFilters);
  const deferredFilters = useDeferredValue(filters);
  const [page, setPage] = useState(0);
  const [result, setResult] = useState<WorkerResults["query"]>(initialResults);
  const [loading, setLoading] = useState(false);
  const [querying, setQuerying] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [loadReport, setLoadReport] = useState<WorkerResults["load"]>();
  const [problem, setProblem] = useState("");
  const [detailKey, setDetailKey] = useState("");
  const [detail, setDetail] = useState<Connection>();
  const invalidTime = Boolean(filters.start && filters.end && Date.parse(filters.start) > Date.parse(filters.end));

  useEffect(() => {
    if (!summary || invalidTime) return;
    let current = true;
    setQuerying(true);
    callWorker("query", { filters: deferredFilters, page }).then(value => {
      if (current) setResult(value);
    }).catch(() => {
      if (current) setProblem("trafficDiagnostics.queryError");
    }).finally(() => {
      if (current) setQuerying(false);
    });
    return () => { current = false; };
  }, [summary, deferredFilters, page, invalidTime, callWorker]);

  useEffect(() => {
    if (!detailKey) return;
    let current = true;
    callWorker("detail", { key: detailKey }).then(row => {
      if (current) setDetail(row);
    }).catch(() => {
      if (current) {
        setDetailKey("");
        setProblem("trafficDiagnostics.queryError");
      }
    });
    return () => { current = false; };
  }, [detailKey, callWorker]);

  function setFilter<K extends keyof Filters>(key: K, value: Filters[K]) {
    setFilters(previous => ({ ...previous, [key]: value }));
    setPage(0);
  }

  function resetFilters() {
    setFilters(emptyFilters);
    setPage(0);
  }

  async function load(sources: ArchiveInput[]) {
    if (!sources.length) return;
    setLoading(true);
    setProblem("");
    try {
      const value = await callWorker("load", { sources });
      setLoadReport(value);
      setSummary(value.summary);
      setPage(0);
    } catch {
      setProblem("trafficDiagnostics.loadError");
    } finally {
      setLoading(false);
    }
  }

  function loadArchives(archives: ArchiveReference[]) {
    picker.onClose();
    const token = getAuthToken();
    if (!token) {
      setProblem("trafficDiagnostics.loadError");
      return;
    }
    void load(archives.map(archive => ({ name: `${archive.identity} · ${archive.node}`, url: archiveUrl(archive), token })));
  }

  async function clearView() {
    try {
      await callWorker("clear", {});
      setSummary(undefined);
      setLoadReport(undefined);
      setResult(initialResults);
      setDetailKey("");
      setDetail(undefined);
      resetFilters();
      setProblem("");
    } catch {
      setProblem("trafficDiagnostics.queryError");
    }
  }

  async function exportResults() {
    setExporting(true);
    setProblem("");
    try {
      const apps = Object.fromEntries([...(summary?.apps || []), "unknown"].map(app => [
        app, t(`trafficDiagnostics.apps.${app}`),
      ])) as Record<AppId, string>;
      const workbook = await callWorker("export", {
        filters,
        labels: {
          apps,
          outcomes: Object.fromEntries(outcomes.map(value => [
            value, t(`trafficDiagnostics.outcomes.${value}`),
          ])) as Record<Outcome, string>,
          columns: t("trafficDiagnostics.columns", { returnObjects: true }),
          requests: t("trafficDiagnostics.sheetRequests"),
          evidence: t("trafficDiagnostics.sheetEvidence"),
        },
      });
      const url = URL.createObjectURL(workbook);
      const link = document.createElement("a");
      link.href = url;
      link.download = `traffic-${filters.identity ? `${filters.identity}-` : ""}${new Date().toISOString().slice(0, 10)}.xlsx`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      setProblem("trafficDiagnostics.exportError");
    } finally {
      setExporting(false);
    }
  }

  const option = (key: SelectField, label: string, values: readonly string[], prefix?: string) => (
    <FormControl key={key}>
      <FormLabel htmlFor={fieldName(key)} fontSize="sm">{label}</FormLabel>
      <Select id={fieldName(key)} value={filters[key]} onChange={event => setFilter(key, event.target.value as Filters[typeof key])}>
        {key !== "sort" && <option value="">{t("trafficDiagnostics.all")}</option>}
        {values.map(value => <option key={value} value={value}>{prefix ? t(`${prefix}.${value}`) : value}</option>)}
      </Select>
    </FormControl>
  );
  const pages = Math.ceil(result.total / PAGE_SIZE);
  const busy = loading || exporting;
  const hasMatches = !invalidTime && result.total > 0;
  const timeZone = Intl.DateTimeFormat(i18n.language).resolvedOptions().timeZone;

  return (
    <AdminShell>
      <Box maxW="1680px" mx="auto" px={{ base: 4, md: 7 }} py={6}>
        <Button as={Link} to="/nodes" variant="link" minH="9" mb={3}>← {t("nodeServices.back")}</Button>
        <Flex justify="space-between" align="start" wrap="wrap" gap={4} mb={5}>
          <Box minW={0}>
            <Heading as="h1" size="lg">{t("trafficDiagnostics.title")}</Heading>
            <Text color="fg.muted" mt={2}>{t("trafficDiagnostics.description")}</Text>
          </Box>
          <HStack flexWrap="wrap" spacing={2}>
            <Button colorScheme="primary" leftIcon={<Icon as={FolderOpenIcon} />} onClick={picker.onOpen} isDisabled={busy}>
              {t("trafficDiagnostics.archives")}
            </Button>
            <Button variant="outline" onClick={() => input.current?.click()} isLoading={loading} isDisabled={exporting}>
              {t("trafficDiagnostics.import")}
            </Button>
            <input hidden type="file" tabIndex={-1} aria-label={t("trafficDiagnostics.import")}
              ref={input} multiple accept=".jsonl,.ndjson,application/x-ndjson"
              onChange={event => {
                const files = Array.from(event.currentTarget.files || []);
                event.currentTarget.value = "";
                void load(files.map(file => ({ name: file.name, file })));
              }} />
          </HStack>
        </Flex>
        <Stack spacing={2} mb={4} aria-live="polite">
          {loading && <Text color="fg.muted" fontSize="sm">{t("trafficDiagnostics.loading")}</Text>}
          {problem && <Alert status="error" borderRadius="lg"><AlertIcon />{t(problem)}</Alert>}
          {!!loadReport?.failed.length && <Alert status="error" borderRadius="lg"><AlertIcon />
            <Text overflowWrap="anywhere">{t("trafficDiagnostics.failedFiles", { files: loadReport.failed.join(", ") })}</Text>
          </Alert>}
          {!!loadReport?.malformed && <Alert status="warning" borderRadius="lg"><AlertIcon />
            {t("trafficDiagnostics.malformed", { count: loadReport.malformed })}
          </Alert>}
          {!!summary?.capped && <Alert status="warning" borderRadius="lg"><AlertIcon />
            {t("trafficDiagnostics.capped", { count: summary.capped })}
          </Alert>}
          {!!summary?.interrupted && <Alert status="warning" borderRadius="lg"><AlertIcon />
            {t("trafficDiagnostics.interrupted", { count: summary.interrupted })}
          </Alert>}
        </Stack>
        {!summary ? <Box {...panel} px={5} py={9} textAlign="center">
          <Heading as="h2" size="sm">{t("trafficDiagnostics.empty")}</Heading>
          <Text color="fg.muted" mt={2}>{t("trafficDiagnostics.emptyHelp")}</Text>
        </Box> : <>
          <Box {...panel} p={{ base: 4, md: 5 }} mb={4}>
            <SimpleGrid columns={{ base: 1, sm: 2, lg: 4 }} gap={4}>
              {option("identity", t("trafficDiagnostics.columns.identity"), summary.identities)}
              {option("node", t("trafficDiagnostics.columns.node"), summary.nodes)}
              {option("app", t("trafficDiagnostics.columns.application"), summary.apps, "trafficDiagnostics.apps")}
              {option("network", t("trafficDiagnostics.columns.network"), ["tcp", "udp"], "trafficDiagnostics.protocols")}
              <FormControl>
                <FormLabel htmlFor={fieldName("search")} fontSize="sm">{t("trafficDiagnostics.search")}</FormLabel>
                <Input id={fieldName("search")} value={filters.search} placeholder={t("trafficDiagnostics.searchPlaceholder")}
                  onChange={event => setFilter("search", event.target.value)} />
              </FormControl>
              {option("outcome", t("trafficDiagnostics.columns.outcome"), outcomes, "trafficDiagnostics.outcomes")}
              {option("sort", t("trafficDiagnostics.sort"), sorts, "trafficDiagnostics.sorts")}
              <Flex align="end"><Button variant="ghost" onClick={resetFilters}>{t("trafficDiagnostics.reset")}</Button></Flex>
              <FormControl isInvalid={invalidTime}>
                <FormLabel htmlFor={fieldName("start")} fontSize="sm">{t("trafficDiagnostics.from")}</FormLabel>
                <Input id={fieldName("start")} type="datetime-local" step={1} value={filters.start}
                  onChange={event => setFilter("start", event.target.value)} />
              </FormControl>
              <FormControl isInvalid={invalidTime}>
                <FormLabel htmlFor={fieldName("end")} fontSize="sm">{t("trafficDiagnostics.to")}</FormLabel>
                <Input id={fieldName("end")} type="datetime-local" step={1} value={filters.end}
                  onChange={event => setFilter("end", event.target.value)} />
              </FormControl>
            </SimpleGrid>
            {invalidTime && <Text role="alert" mt={3} fontSize="sm" color="red.600" _dark={{ color: "red.300" }}>
              {t("trafficDiagnostics.badTime")}
            </Text>}
            <Text color="fg.muted" fontSize="sm" mt={4}>
              {t("trafficDiagnostics.domainAndZone", { timeZone })}
            </Text>
          </Box>
          <Box {...panel} overflow="hidden">
            <Flex justify="space-between" align="center" gap={3} wrap="wrap" px={4} py={3}
              borderBottomWidth="1px" borderColor="border.subtle">
              <Box role="status">
                <Text fontWeight="semibold">
                  {t("trafficDiagnostics.resultCount", { count: invalidTime ? 0 : result.total, total: summary.count })}
                </Text>
                <Text fontSize="sm" color="fg.muted">
                  {t("trafficDiagnostics.captureCount", { count: summary.captureCount })}
                  {!!summary.unclosed && ` · ${t("trafficDiagnostics.unclosed", { count: summary.unclosed })}`}
                </Text>
              </Box>
              <HStack wrap="wrap">
                <Button variant="ghost" isDisabled={busy} onClick={clearView}>{t("trafficDiagnostics.clearView")}</Button>
                <Button colorScheme="primary" leftIcon={<Icon as={ArrowDownTrayIcon} />} isLoading={exporting}
                  isDisabled={!hasMatches || loading || querying || filters !== deferredFilters} onClick={exportResults}>
                  {t("trafficDiagnostics.export")}
                </Button>
              </HStack>
            </Flex>
            {!hasMatches ? <Text color="fg.muted" px={4} py={8} textAlign="center">
              {t(summary.count ? "trafficDiagnostics.noMatches" : "trafficDiagnostics.noRequests")}
            </Text> : <TrafficResults rows={result.rows} onDetail={key => { setDetail(undefined); setDetailKey(key); }} />}
            {hasMatches && pages > 1 && <Flex px={4} py={3} align="center" gap={3} justify="space-between" wrap="wrap">
              <Text fontSize="sm">{t("trafficDiagnostics.page", { page: result.page + 1, pages })}</Text>
              <HStack>
                <Button size="sm" variant="outline" isDisabled={querying || !result.page} onClick={() => setPage(result.page - 1)}>
                  {t("trafficDiagnostics.previous")}
                </Button>
                <Button size="sm" variant="outline" isDisabled={querying || result.page + 1 >= pages} onClick={() => setPage(result.page + 1)}>
                  {t("trafficDiagnostics.next")}
                </Button>
              </HStack>
            </Flex>}
          </Box>
        </>}
      </Box>
      {picker.isOpen && <ArchivePicker onClose={picker.onClose} onLoad={loadArchives} />}
      {detailKey && <TrafficDetail key={detailKey} row={detail} onClose={() => setDetailKey("")} />}
      <Footer />
    </AdminShell>
  );
}
