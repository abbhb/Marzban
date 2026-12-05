import {
  Badge, Box, Button, Drawer, DrawerBody, DrawerCloseButton, DrawerContent, DrawerHeader, DrawerOverlay,
  Flex, HStack, SimpleGrid, Spinner, Stack, Table, Tbody, Td, Text, Th, Thead, Tr, VisuallyHidden,
} from "@chakra-ui/react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Connection, ConnectionRow, TrafficEvent } from "./records";

export const formatTime = (timestamp: string, language: string) => new Intl.DateTimeFormat(language, {
  month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
}).format(new Date(timestamp));

const outcomeColors = { reply: "green", sent: "orange", opened: "blue", requested: "gray", issue: "red" };

function Application({ row }: { row: ConnectionRow }) {
  const { t } = useTranslation();
  return (
    <HStack spacing={1} flexWrap="wrap">
      {row.apps.length ? row.apps.map(({ app, domain }) => (
        <Badge key={app} textTransform="none" colorScheme="purple" title={domain}>
          {t(`trafficDiagnostics.apps.${app}`)}
        </Badge>
      )) : <Badge textTransform="none">{t("trafficDiagnostics.apps.unknown")}</Badge>}
    </HStack>
  );
}

function Result({ row }: { row: ConnectionRow }) {
  const { t } = useTranslation();
  return <Stack spacing={1} align="start">
    <Badge textTransform="none" whiteSpace="normal" colorScheme={outcomeColors[row.outcome]}>
      {t(`trafficDiagnostics.outcomes.${row.outcome}`)}
    </Badge>
    {row.errorCount > 0 && row.outcome !== "issue" && <Text fontSize="xs" color="red.600" _dark={{ color: "red.300" }}>
      {t("trafficDiagnostics.errorsSeen", { count: row.errorCount })}
    </Text>}
  </Stack>;
}

const formatDial = (ms?: number) => ms === undefined ? "—" : `${Number(ms.toFixed(2))} ms`;

export function TrafficResults({ rows, onDetail }: { rows: ConnectionRow[]; onDetail: (key: string) => void }) {
  const { t, i18n } = useTranslation();
  const open = (row: ConnectionRow) => (
    <Button variant="outline" size="sm" minH="9" onClick={() => onDetail(row.key)}>
      {t("trafficDiagnostics.details")}
    </Button>
  );
  return <>
    <Box display={{ base: "none", xl: "block" }}>
      <Table size="sm" style={{ tableLayout: "fixed" }} aria-label={t("trafficDiagnostics.title")}>
        <Thead bg="surface.table-head">
          <Tr>
            <Th w="16%">{t("trafficDiagnostics.time")}</Th>
            <Th w="16%">{t("trafficDiagnostics.accountAndNode")}</Th>
            <Th>{t("trafficDiagnostics.appAndTarget")}</Th>
            <Th w="9%">{t("trafficDiagnostics.columns.network")}</Th>
            <Th w="16%">{t("trafficDiagnostics.columns.outcome")}</Th>
            <Th w="12%" isNumeric>{t("trafficDiagnostics.dial")}</Th>
            <Th w="86px"><VisuallyHidden>{t("trafficDiagnostics.details")}</VisuallyHidden></Th>
          </Tr>
        </Thead>
        <Tbody>
          {rows.map(row => <Tr key={row.key} _hover={{ bg: "surface.hover" }}>
            <Td py={3}><Text fontSize="sm" style={{ fontVariantNumeric: "tabular-nums" }}>{formatTime(row.primary.timestamp, i18n.language)}</Text></Td>
            <Td py={3} overflowWrap="anywhere">
              <Text fontWeight="semibold">{row.primary.identity}</Text>
              <Text color="fg.muted" fontSize="sm">{row.primary.node}</Text>
            </Td>
            <Td py={3} overflowWrap="anywhere">
              <Text fontFamily="mono" fontSize="sm" mb={1}>{row.primary.target || "—"}</Text>
              <Application row={row} />
            </Td>
            <Td py={3}><Badge>{row.primary.network?.toUpperCase() || "—"}</Badge></Td>
            <Td py={3}><Result row={row} /></Td>
            <Td py={3} isNumeric><Text style={{ fontVariantNumeric: "tabular-nums" }}>{formatDial(row.dialMs)}</Text></Td>
            <Td py={3} px={2}>{open(row)}</Td>
          </Tr>)}
        </Tbody>
      </Table>
    </Box>
    <Box display={{ base: "block", xl: "none" }}>
      {rows.map(row => <Box key={row.key} px={4} py={3} borderBottomWidth="1px" borderColor="border.subtle" overflowWrap="anywhere">
        <Flex justify="space-between" gap={2} align="start">
          <Text fontFamily="mono" fontSize="sm" fontWeight="semibold" minW={0}>
            {row.primary.target || "—"}
          </Text>
          <Badge>{row.primary.network?.toUpperCase() || "—"}</Badge>
        </Flex>
        <Box mt={2}><Application row={row} /></Box>
        <Text fontSize="sm" color="fg.muted" my={2}>
          {row.primary.identity} · {row.primary.node} · {formatTime(row.primary.timestamp, i18n.language)}
        </Text>
        <Flex justify="space-between" align="center" wrap="wrap" gap={2}>
          <HStack wrap="wrap"><Result row={row} />{row.dialMs !== undefined && <Text fontSize="sm">{formatDial(row.dialMs)}</Text>}</HStack>
          {open(row)}
        </Flex>
      </Box>)}
    </Box>
  </>;
}

function Field({ label, value }: { label: string; value?: string | number }) {
  if (value === undefined || value === "") return null;
  return <Box minW={0}>
    <Text as="dt" fontSize="sm" color="fg.muted">{label}</Text>
    <Text as="dd" fontFamily="mono" fontSize="sm" overflowWrap="anywhere">{value}</Text>
  </Box>;
}

function EventRow({ event }: { event: TrafficEvent }) {
  const { t } = useTranslation();
  return <Box as="li" listStyleType="none" borderWidth="1px" borderColor="border.subtle" bg="surface.input" p={3} borderRadius="xl">
    <Flex wrap="wrap" justify="space-between" align="center" gap={1}>
      <Text fontWeight="semibold">{t(`trafficDiagnostics.events.${event.event}`, { defaultValue: event.event })}</Text>
      <Text as="time" dateTime={event.timestamp} dir="ltr" fontFamily="mono" fontSize="xs" color="fg.muted" overflowWrap="anywhere">
        {event.timestamp}
      </Text>
    </Flex>
    {event.outcome && <Text fontSize="sm" color="fg.muted" mt={1}>
      {t(`trafficDiagnostics.eventOutcomes.${event.outcome}`, { defaultValue: event.outcome })}
      {event.error_kind ? ` · ${event.error_kind}` : ""}
    </Text>}
    <SimpleGrid as="dl" columns={{ base: 1, sm: 2 }} spacing={2} mt={2}>
      <Field label={t("trafficDiagnostics.columns.target")} value={event.target} />
      <Field label={t("trafficDiagnostics.columns.dialTarget")} value={event.dial_target} />
      <Field label={t("trafficDiagnostics.columns.remote")} value={event.remote} />
      <Field label={t("trafficDiagnostics.columns.local")} value={event.local} />
      <Field label={t("trafficDiagnostics.columns.family")} value={event.remote_family} />
      <Field label={t("trafficDiagnostics.columns.outbound")} value={event.outbound} />
      <Field label={t("trafficDiagnostics.dial")} value={event.duration_us === undefined ? undefined : formatDial(event.duration_us / 1000)} />
      <Field label={t("trafficDiagnostics.columns.datagram")} value={event.datagram_bytes} />
    </SimpleGrid>
  </Box>;
}

export function TrafficDetail({ row, onClose }: { row?: Connection; onClose: () => void }) {
  const { t } = useTranslation();
  const [visible, setVisible] = useState(50);
  return (
    <Drawer isOpen onClose={onClose} placement="end" size="lg">
      <DrawerOverlay />
      <DrawerContent>
        <DrawerCloseButton aria-label={t("trafficDiagnostics.close")} />
        <DrawerHeader pe={12}>
          {t("trafficDiagnostics.details")}
          {row && <Text fontFamily="mono" fontSize="sm" fontWeight="normal" overflowWrap="anywhere" mt={1}>
            {row.primary.target || "—"}
          </Text>}
        </DrawerHeader>
        <DrawerBody pb={6}>
          {!row ? <HStack role="status"><Spinner size="sm" /><Text>{t("trafficDiagnostics.loading")}</Text></HStack> : <>
            <HStack gap={2} wrap="wrap" mb={3}><Application row={row} /><Result row={row} /></HStack>
            <SimpleGrid as="dl" columns={{ base: 1, sm: 2 }} spacing={3} p={4} bg="surface.inset" borderRadius="xl">
              <Field label={t("trafficDiagnostics.columns.identity")} value={row.primary.identity} />
              <Field label={t("trafficDiagnostics.columns.node")} value={row.primary.node} />
              <Field label={t("trafficDiagnostics.columns.source")} value={row.primary.source} />
              <Field label={t("trafficDiagnostics.columns.routeTarget")} value={row.primary.route_target} />
              <Field label={t("trafficDiagnostics.columns.inbound")} value={row.primary.inbound} />
              <Field label={t("trafficDiagnostics.columns.outbound")} value={row.primary.outbound} />
              <Field label={t("trafficDiagnostics.columns.rule")} value={row.primary.rule} />
              <Field label={t("trafficDiagnostics.columns.basis")} value={row.apps.map(hint => hint.domain).join(", ")} />
              <Field label={t("trafficDiagnostics.columns.requestId")} value={row.primary.request_id} />
              <Field label={t("trafficDiagnostics.columns.captureId")} value={row.primary.capture_id} />
            </SimpleGrid>
            <Text as="h3" fontWeight="semibold" my={4}>{t("trafficDiagnostics.sheetEvidence")} · {row.events.length}</Text>
            <Stack as="ol" m={0} spacing={2}>
              {row.events.slice(0, visible).map((event, index) => <EventRow key={`${event.timestamp}-${index}`} event={event} />)}
            </Stack>
            {visible < row.events.length && <Button variant="outline" mt={3} onClick={() => setVisible(visible + 50)}>
              {t("trafficDiagnostics.moreEvents")}
            </Button>}
          </>}
        </DrawerBody>
      </DrawerContent>
    </Drawer>
  );
}
