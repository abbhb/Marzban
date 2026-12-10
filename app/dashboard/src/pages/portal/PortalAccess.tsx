import {
  Accordion,
  AccordionButton,
  AccordionIcon,
  AccordionItem,
  AccordionPanel,
  Alert,
  AlertDescription,
  AlertIcon,
  AlertDialog,
  AlertDialogBody,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogOverlay,
  Badge,
  Box,
  Button,
  Card,
  CardBody,
  chakra,
  FormControl,
  FormHelperText,
  FormLabel,
  Grid,
  Heading,
  HStack,
  Input,
  Modal,
  ModalBody,
  ModalCloseButton,
  ModalContent,
  ModalHeader,
  ModalOverlay,
  Spinner,
  Text,
  useDisclosure,
  useToast,
  VStack,
} from "@chakra-ui/react";
import { PlusIcon } from "@heroicons/react/24/outline";
import { LiquidSurface } from "components/LiquidSurface";
import { SubscriptionLinkField } from "components/SubscriptionLinkField";
import { ShadowrocketImport } from "components/ShadowrocketImport";
import { QRCodeCanvas } from "qrcode.react";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { portalFetch } from "service/http";
import {
  MgmaIssue,
  SubscriptionLink,
  SubscriptionLinkDetail,
} from "types/Commerce";
import { usePortalContext } from "./PortalLayout";

const QRCode = chakra(QRCodeCanvas);
const AddIcon = chakra(PlusIcon, { baseStyle: { w: 5, h: 5 } });
const dateTime = (value: string) => new Date(value).toLocaleString();

export const PortalAccess = () => {
  const { me } = usePortalContext();
  const { t } = useTranslation();
  const toast = useToast();
  const [links, setLinks] = useState<SubscriptionLink[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [selected, setSelected] = useState<SubscriptionLinkDetail | null>(null);
  const [deleting, setDeleting] = useState<SubscriptionLink | null>(null);
  const [now, setNow] = useState(Date.now());
  const requestSequence = useRef(0);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const cancelRegenerateRef = useRef<HTMLButtonElement>(null);
  const regenerateDialog = useDisclosure();
  // Usage status is populated as soon as the first purchase creates a proxy user.
  const canCreate = me.usage.status === "active" || me.usage.status === "on_hold";
  const linkName = (link: SubscriptionLink) =>
    link.id === 0
      ? t("subscriptionLinks.legacyLink")
      : link.name || t("subscriptionLinks.defaultName", { id: link.id });
  const statusOf = (link: SubscriptionLink) =>
    link.status === "active" &&
    link.expires_at &&
    Date.parse(link.expires_at) <= now
      ? "expired"
      : link.status;

  const loadLinks = useCallback(async () => {
    const sequence = ++requestSequence.current;
    setLoading(true);
    try {
      const result = await portalFetch<SubscriptionLink[]>(
        "/portal/subscription-links",
        { cache: "no-store" }
      );
      if (sequence !== requestSequence.current) return;
      setLinks(result);
      setLoadError(false);
    } catch {
      if (sequence === requestSequence.current) setLoadError(true);
    } finally {
      if (sequence === requestSequence.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadLinks();
    return () => {
      requestSequence.current += 1;
    };
  }, [loadLinks]);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (selected?.expires_at && Date.parse(selected.expires_at) <= now)
      setSelected(null);
  }, [now, selected]);

  const showError = () =>
    toast({
      title: t("portal.requestFailed"),
      status: "error",
      position: "top",
    });

  const createLink = async () => {
    setBusy("create");
    requestSequence.current += 1;
    try {
      const link = await portalFetch<SubscriptionLinkDetail>(
        "/portal/subscription-links",
        {
          method: "POST",
          body: { name: name.trim() },
        }
      );
      setName("");
      setSelected(link);
      await loadLinks();
    } catch {
      showError();
    } finally {
      setBusy(null);
    }
  };

  const revealLink = async (link: SubscriptionLink) => {
    setBusy(`reveal:${link.id}`);
    try {
      setSelected(
        await portalFetch<SubscriptionLinkDetail>(
          `/portal/subscription-links/${link.id}`,
          { cache: "no-store" }
        )
      );
    } catch {
      showError();
      void loadLinks();
    } finally {
      setBusy(null);
    }
  };

  const deleteLink = async () => {
    if (!deleting) return;
    setBusy("delete");
    requestSequence.current += 1;
    try {
      await portalFetch(`/portal/subscription-links/${deleting.id}`, {
        method: "DELETE",
      });
      setLinks((current) => current.filter((link) => link.id !== deleting.id));
      if (selected?.id === deleting.id) setSelected(null);
      setDeleting(null);
      toast({
        title: t("subscriptionLinks.deleted"),
        status: "success",
        position: "top",
      });
      await loadLinks();
    } catch {
      showError();
    } finally {
      setBusy(null);
    }
  };

  const regenerateSubscription = async () => {
    setBusy("regenerate");
    requestSequence.current += 1;
    try {
      const grant = await portalFetch<MgmaIssue>(
        "/portal/subscription/regenerate",
        { method: "POST" }
      );
      setLinks([]);
      setSelected({
        ...grant,
        id: 0,
        name: "",
        status: "active",
        can_reveal: true,
        clients: [],
      });
      regenerateDialog.onClose();
      toast({
        title: t("mgma.subscriptionRegenerated"),
        status: "success",
        position: "top",
      });
      await loadLinks();
    } catch {
      showError();
    } finally {
      setBusy(null);
    }
  };

  return (
    <VStack align="stretch" spacing="6" minW="0">
      <Box>
        <Heading size="lg" letterSpacing="-.035em">
          {t("portal.accessTitle")}
        </Heading>
        <Text mt="2" color="fg.muted">
          {t("subscriptionLinks.subtitle")}
        </Text>
      </Box>
      <Grid
        templateColumns={{
          base: "1fr",
          xl: "minmax(0, 1.4fr) minmax(280px, .6fr)",
        }}
        gap="5"
        alignItems="start"
      >
        <VStack align="stretch" spacing="5" minW="0">
          <LiquidSurface as={Card} rounded="3xl" minW="0">
            <CardBody p={{ base: 5, md: 7 }}>
              <Heading size="md">{t("subscriptionLinks.create")}</Heading>
              <Text mt="2" color="fg.muted" fontSize="sm">
                {t("subscriptionLinks.createHelp")}
              </Text>
              <Box
                as="form"
                mt="5"
                onSubmit={(event: FormEvent) => {
                  event.preventDefault();
                  if (!busy && canCreate) void createLink();
                }}
              >
                <FormControl>
                  <FormLabel htmlFor="subscription-link-name">
                    {t("subscriptionLinks.name")}
                  </FormLabel>
                  <Input
                    id="subscription-link-name"
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                    maxLength={80}
                    placeholder={t("subscriptionLinks.namePlaceholder")}
                    isDisabled={Boolean(busy)}
                  />
                  <FormHelperText>
                    {t("subscriptionLinks.nameHelp")}
                  </FormHelperText>
                </FormControl>
                <Button
                  type="submit"
                  mt="4"
                  colorScheme="primary"
                  leftIcon={<AddIcon aria-hidden="true" />}
                  isLoading={busy === "create"}
                  isDisabled={Boolean(busy) || !canCreate}
                >
                  {t("subscriptionLinks.create")}
                </Button>
              </Box>
            </CardBody>
          </LiquidSurface>
          <HStack justify="space-between" flexWrap="wrap" gap="2">
            <Heading size="md">
              {t("subscriptionLinks.myLinks", { count: links.length })}
            </Heading>
            <Button
              variant="outline"
              size="sm"
              minH="10"
              onClick={() => void loadLinks()}
              isLoading={loading}
              isDisabled={Boolean(busy)}
            >
              {t("subscriptionLinks.refreshList")}
            </Button>
          </HStack>
          {loadError && (
            <Alert status="error" rounded="2xl">
              <AlertIcon />
              <AlertDescription>{t("portal.dataLoadError")}</AlertDescription>
            </Alert>
          )}
          {loading && !links.length ? (
            <VStack py="10">
              <Spinner color="primary.500" />
              <Text color="fg.muted">{t("subscriptionLinks.loading")}</Text>
            </VStack>
          ) : !loadError && !links.length ? (
            <Card variant="glass">
              <CardBody py="10" textAlign="center">
                <Text color="fg.muted">{t("subscriptionLinks.empty")}</Text>
              </CardBody>
            </Card>
          ) : null}
          {links.map((link) => {
            const status = statusOf(link);
            const latest = link.clients[0];
            return (
              <LiquidSurface as={Card} rounded="3xl" key={link.id} minW="0">
                <CardBody p={{ base: 5, md: 6 }}>
                  <HStack
                    align="start"
                    justify="space-between"
                    gap="3"
                    flexWrap="wrap"
                  >
                    <Box flex="1" minW="0">
                      <Heading size="sm" overflowWrap="anywhere">
                        {linkName(link)}
                      </Heading>
                      <Text mt="2" fontSize="sm" color="fg.muted">
                        {t("subscriptionLinks.createdAt", {
                          time: dateTime(link.issued_at),
                        })}
                      </Text>
                      <Text mt="1" fontSize="sm" color="fg.muted">
                        {link.expires_at
                          ? t("subscriptionLinks.expiresAt", {
                              time: dateTime(link.expires_at),
                            })
                          : t("mgma.permanent")}
                      </Text>
                    </Box>
                    <Badge
                      rounded="full"
                      px="3"
                      py="1"
                      colorScheme={status === "active" ? "green" : "gray"}
                    >
                      {t(`subscriptionLinks.status.${status}`)}
                    </Badge>
                  </HStack>
                  {link.id === 0 && (
                    <Text mt="3" fontSize="sm" color="fg.muted">
                      {t("subscriptionLinks.legacyHelp")}
                    </Text>
                  )}
                  {!link.clients.length ? (
                    <Text mt="4" fontSize="sm" color="fg.muted">
                      {t("subscriptionLinks.noClients")}
                    </Text>
                  ) : (
                    <Accordion allowToggle mt="4">
                      <AccordionItem border="0">
                        <AccordionButton px="0" py="3" gap="2">
                          <Box flex="1" textAlign="start" minW="0">
                            <Text fontWeight="600">
                              {t("subscriptionLinks.clients", {
                                count: link.clients.length,
                              })}
                            </Text>
                            <Text
                              mt="1"
                              fontSize="sm"
                              color="fg.muted"
                              overflowWrap="anywhere"
                            >
                              {latest.client_name ||
                                t("subscriptionLinks.unknownClient")}{" "}
                              · {dateTime(latest.last_seen_at)}
                            </Text>
                          </Box>
                          <AccordionIcon />
                        </AccordionButton>
                        <AccordionPanel px="0" pb="0">
                          <VStack align="stretch" spacing="3">
                            {link.clients.map((client) => (
                              <Box
                                key={client.id}
                                layerStyle="glassSubtle"
                                rounded="xl"
                                p="4"
                                fontSize="sm"
                                overflowWrap="anywhere"
                              >
                                <Text fontWeight="700">
                                  {client.client_name ||
                                    t("subscriptionLinks.unknownClient")}
                                </Text>
                                <Text mt="1" color="fg.muted">
                                  User-Agent:{" "}
                                  {client.user_agent ||
                                    t("subscriptionLinks.notReported")}
                                </Text>
                                {client.client_type && (
                                  <Text mt="1">
                                    {t("subscriptionLinks.format")}:{" "}
                                    {client.client_type}
                                  </Text>
                                )}
                                {(client.device_name || client.device_os) && (
                                  <Text mt="1">
                                    {t("subscriptionLinks.device")}:{" "}
                                    {[client.device_name, client.device_os]
                                      .filter(Boolean)
                                      .join(" · ")}
                                  </Text>
                                )}
                                {client.device_id && (
                                  <Text mt="1">
                                    {t("subscriptionLinks.deviceId")}:{" "}
                                    {client.device_id}
                                  </Text>
                                )}
                                <Text mt="2">
                                  {t("subscriptionLinks.lastIp")}:{" "}
                                  {client.last_ip ||
                                    t("subscriptionLinks.notReported")}
                                </Text>
                                <Text mt="1">
                                  {t("subscriptionLinks.firstSeen", {
                                    time: dateTime(client.first_seen_at),
                                  })}
                                </Text>
                                <Text mt="1">
                                  {t("subscriptionLinks.lastSeen", {
                                    time: dateTime(client.last_seen_at),
                                  })}
                                </Text>
                                <Text mt="1">
                                  {t("subscriptionLinks.requests", {
                                    count: client.request_count,
                                  })}
                                </Text>
                              </Box>
                            ))}
                          </VStack>
                        </AccordionPanel>
                      </AccordionItem>
                    </Accordion>
                  )}
                  <HStack mt="4" spacing="3" flexWrap="wrap" gap="2">
                    <Button
                      variant="outline"
                      minH="10"
                      onClick={() => void revealLink(link)}
                      isLoading={busy === `reveal:${link.id}`}
                      isDisabled={
                        Boolean(busy) || !link.can_reveal || status !== "active"
                      }
                    >
                      {t("subscriptionLinks.view")}
                    </Button>
                    <Button
                      variant="ghost"
                      minH="10"
                      colorScheme="red"
                      onClick={() => setDeleting(link)}
                      isDisabled={Boolean(busy)}
                    >
                      {t("subscriptionLinks.delete")}
                    </Button>
                  </HStack>
                </CardBody>
              </LiquidSurface>
            );
          })}
        </VStack>
        <VStack align="stretch" spacing="5" minW="0">
          <LiquidSurface as={Card} rounded="3xl">
            <CardBody p="6">
              <Text color="fg.subtle" fontSize="sm">
                {t("portal.accessBoundTo", { username: me.username })}
              </Text>
              <Heading mt="2" size="md">
                {me.subscription?.plan_name || t("portal.noPlan")}
              </Heading>
              <Text mt="4" color="fg.muted" fontSize="sm">
                {t("portal.accessPlanHelp")}
              </Text>
            </CardBody>
          </LiquidSurface>
          <Alert status="info" rounded="2xl" alignItems="start">
            <AlertIcon mt="1" />
            <AlertDescription fontSize="sm">
              {t("subscriptionLinks.clientHelp")}
            </AlertDescription>
          </Alert>
          <LiquidSurface as={Card} rounded="3xl">
            <CardBody p="6">
              <Heading size="sm">{t("subscriptionLinks.resetTitle")}</Heading>
              <Text mt="3" color="fg.muted" fontSize="sm">
                {t("subscriptionLinks.revokeHelp")}
              </Text>
              <Button
                mt="4"
                variant="outline"
                colorScheme="orange"
                w="full"
                whiteSpace="normal"
                h="auto"
                minH="11"
                py="2"
                onClick={regenerateDialog.onOpen}
                isDisabled={!canCreate || Boolean(busy)}
              >
                {t("subscriptionLinks.resetButton")}
              </Button>
            </CardBody>
          </LiquidSurface>
        </VStack>
      </Grid>
      <Modal
        isOpen={Boolean(selected)}
        onClose={() => setSelected(null)}
        isCentered
        size="2xl"
      >
        <ModalOverlay bg="blackAlpha.400" backdropFilter="blur(16px)" />
        <ModalContent mx="3" minW="0">
          <ModalHeader pr="12" overflowWrap="anywhere">
            {selected && linkName(selected)}
          </ModalHeader>
          <ModalCloseButton />
          <ModalBody pb="6">
            {selected && (
              <VStack align="stretch" spacing="4">
                <Text color="fg.muted" fontSize="sm">
                  {selected.expires_at
                    ? t("subscriptionLinks.expiresAt", {
                        time: dateTime(selected.expires_at),
                      })
                    : t("mgma.permanent")}
                </Text>
                <SubscriptionLinkField value={selected.url} />
                <ShadowrocketImport value={selected.url} />
                <Box bg="white" p="3" rounded="2xl" alignSelf="center">
                  <QRCode
                    value={selected.url}
                    size={190}
                    aria-label={t("subscriptionLinks.qrCode")}
                  />
                </Box>
                <Text fontSize="sm" color="fg.muted">
                  {t("subscriptionLinks.keepPrivate")}
                </Text>
              </VStack>
            )}
          </ModalBody>
        </ModalContent>
      </Modal>
      <AlertDialog
        isOpen={Boolean(deleting)}
        leastDestructiveRef={cancelRef}
        onClose={() => {
          if (!busy) setDeleting(null);
        }}
        isCentered
      >
        <AlertDialogOverlay bg="blackAlpha.400" backdropFilter="blur(16px)">
          <AlertDialogContent mx="3">
            <AlertDialogHeader>
              {t("subscriptionLinks.deleteTitle")}
            </AlertDialogHeader>
            <AlertDialogBody overflowWrap="anywhere">
              {t("subscriptionLinks.deletePrompt", {
                name: deleting ? linkName(deleting) : "",
              })}
            </AlertDialogBody>
            <AlertDialogFooter gap="3">
              <Button
                ref={cancelRef}
                onClick={() => setDeleting(null)}
                isDisabled={Boolean(busy)}
              >
                {t("cancel")}
              </Button>
              <Button
                colorScheme="red"
                onClick={() => void deleteLink()}
                isLoading={busy === "delete"}
              >
                {t("subscriptionLinks.delete")}
              </Button>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialogOverlay>
      </AlertDialog>
      <AlertDialog
        isOpen={regenerateDialog.isOpen}
        leastDestructiveRef={cancelRegenerateRef}
        onClose={() => {
          if (!busy) regenerateDialog.onClose();
        }}
        isCentered
      >
        <AlertDialogOverlay bg="blackAlpha.400" backdropFilter="blur(16px)">
          <AlertDialogContent mx="3">
            <AlertDialogHeader>
              {t("subscriptionLinks.resetTitle")}
            </AlertDialogHeader>
            <AlertDialogBody>
              {t("subscriptionLinks.resetPrompt")}
            </AlertDialogBody>
            <AlertDialogFooter gap="3">
              <Button
                ref={cancelRegenerateRef}
                onClick={regenerateDialog.onClose}
                isDisabled={Boolean(busy)}
              >
                {t("cancel")}
              </Button>
              <Button
                colorScheme="orange"
                onClick={() => void regenerateSubscription()}
                isLoading={busy === "regenerate"}
              >
                {t("subscriptionLinks.resetButton")}
              </Button>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialogOverlay>
      </AlertDialog>
    </VStack>
  );
};
