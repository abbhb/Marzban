import {
  Alert, AlertIcon, Box, Button, Checkbox, Flex, FormControl, FormLabel, HStack, Input,
  Modal, ModalBody, ModalCloseButton, ModalContent, ModalFooter, ModalHeader, ModalOverlay,
  Spinner, Stack, Text,
} from "@chakra-ui/react";
import { useDeferredValue, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useQuery } from "react-query";
import { fetch } from "service/http";

export type ArchiveReference = {
  identity: string;
  node: string;
  started_at: string;
  source: number;
  user_id: string;
  capture_id: string;
  bytes: number;
};

type Catalog = { archives: ArchiveReference[]; total: number; unavailable: number };
const pageSize = 20;
const archiveKey = (archive: ArchiveReference) => `${archive.source}/${archive.user_id}/${archive.capture_id}`;

export function archiveUrl(archive: ArchiveReference) {
  const base = new URL(import.meta.env.VITE_BASE_API || "/api/", window.location.origin);
  base.pathname = base.pathname.replace(/\/?$/, "/");
  const path = archiveKey(archive).split("/").map(encodeURIComponent).join("/");
  return new URL(`traffic-diagnostics/archives/${path}`, base).href;
}

export function ArchivePicker({ onClose, onLoad }: {
  onClose: () => void;
  onLoad: (archives: ArchiveReference[]) => void;
}) {
  const { t, i18n } = useTranslation();
  const input = useRef<HTMLInputElement>(null);
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Record<string, ArchiveReference>>({});
  const searchTerm = useDeferredValue(search.trim());
  const selectedArchives = Object.values(selected);
  const query = useQuery(["traffic-archives", searchTerm, offset], ({ signal }) => fetch<Catalog>(
    "/traffic-diagnostics/archives", { params: { search: searchTerm, offset, limit: pageSize }, signal },
  ), { retry: false, cacheTime: 0, keepPreviousData: true, refetchOnWindowFocus: false });
  const catalog = query.data;

  return (
    <Modal isOpen onClose={onClose} initialFocusRef={input} size="xl" scrollBehavior="inside">
      <ModalOverlay />
      <ModalContent mx={3}>
        <ModalHeader>{t("trafficDiagnostics.archives")}</ModalHeader>
        <ModalCloseButton aria-label={t("trafficDiagnostics.close")} />
        <ModalBody>
          <FormControl>
            <FormLabel htmlFor="traffic-archive-search">{t("trafficDiagnostics.archiveSearch")}</FormLabel>
            <Input id="traffic-archive-search" ref={input} value={search} maxLength={100}
              onChange={event => { setSearch(event.target.value); setOffset(0); }} />
          </FormControl>
          {query.isError && <Alert mt={4} status="error" borderRadius="lg">
            <AlertIcon />
            <Text flex={1}>{t("trafficDiagnostics.catalogError")}</Text>
            <Button variant="outline" size="sm" onClick={() => query.refetch()}>{t("hostsPage.retry")}</Button>
          </Alert>}
          {!!catalog?.unavailable && <Alert mt={4} status="warning" borderRadius="lg">
            <AlertIcon />{t("trafficDiagnostics.unavailable", { count: catalog.unavailable })}
          </Alert>}
          {query.isLoading && <HStack my={5} role="status"><Spinner size="sm" /><Text>{t("trafficDiagnostics.loading")}</Text></HStack>}
          {catalog && !catalog.archives.length && (
            <Text py={5} color="fg.muted">{t(searchTerm ? "trafficDiagnostics.noMatches" : "trafficDiagnostics.noArchives")}</Text>
          )}
          <Stack spacing={2} mt={4}>
            {catalog?.archives.map(archive => {
              const key = archiveKey(archive);
              return (
                <Checkbox key={key} isChecked={Boolean(selected[key])} minH="11" p={3} alignItems="start"
                  borderRadius="control" borderWidth="1px" borderColor="border.subtle" bg="surface.input"
                  onChange={() => setSelected(current => {
                    const next = { ...current };
                    if (next[key]) delete next[key];
                    else next[key] = archive;
                    return next;
                  })}>
                  <Box overflowWrap="anywhere">
                    <Text fontWeight="semibold">{archive.identity} · {archive.node}</Text>
                    <Text fontSize="sm" color="fg.muted">
                      {new Date(archive.started_at).toLocaleString(i18n.language)} · {Math.ceil(archive.bytes / 1024)} KiB
                    </Text>
                  </Box>
                </Checkbox>
              );
            })}
          </Stack>
          {catalog && catalog.total > pageSize && <Flex gap={2} justify="end" mt={4}>
            <Button size="sm" variant="outline" isDisabled={!offset || query.isFetching} onClick={() => setOffset(offset - pageSize)}>
              {t("trafficDiagnostics.previous")}
            </Button>
            <Button size="sm" variant="outline" isDisabled={offset + pageSize >= catalog.total || query.isFetching}
              onClick={() => setOffset(offset + pageSize)}>{t("trafficDiagnostics.next")}</Button>
          </Flex>}
        </ModalBody>
        <ModalFooter gap={3} flexWrap="wrap">
          <Button variant="ghost" onClick={onClose}>{t("trafficDiagnostics.close")}</Button>
          <Button colorScheme="primary" isDisabled={!selectedArchives.length} onClick={() => onLoad(selectedArchives)}>
            {t("trafficDiagnostics.loadSelected", { count: selectedArchives.length })}
          </Button>
        </ModalFooter>
      </ModalContent>
    </Modal>
  );
}
