import {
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
  Flex,
  Grid,
  Heading,
  HStack,
  Spinner,
  Text,
  useDisclosure,
  useToast,
  VStack,
} from "@chakra-ui/react";
import { BootReady } from "components/BootReady";
import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { portalFetch } from "service/http";
import { PortalPurchaseResult, SubscriptionPlan } from "types/Commerce";
import { formatBytes } from "utils/formatByte";
import { usePortalContext } from "./PortalLayout";

const money = (minor: number): string => `¥${(minor / 100).toFixed(2)}`;

export const PortalPlans = () => {
  const { me, plans, plansError, plansLoading, applyPurchase, loadPlans } =
    usePortalContext();
  const { t } = useTranslation();
  const toast = useToast();
  const dialog = useDisclosure();
  const cancelRef = useRef<HTMLButtonElement>(null);
  const [selectedPlan, setSelectedPlan] = useState<SubscriptionPlan | null>(
    null
  );
  const [purchaseAttemptKey, setPurchaseAttemptKey] = useState<string | null>(
    null
  );
  const [purchasingPlanId, setPurchasingPlanId] = useState<number | null>(null);
  const [selectedDuration, setSelectedDuration] = useState<number | null>(null);
  const sortedPlans = useMemo(
    () => [...plans].sort((a, b) => a.price_minor - b.price_minor),
    [plans]
  );
  const durations = useMemo(
    () => [...new Set(plans.map((plan) => plan.duration_days))].sort((a, b) => a - b),
    [plans]
  );
  const activeDuration =
    durations.find((days) => days === selectedDuration) ?? null;
  const visiblePlans =
    activeDuration === null
      ? sortedPlans
      : sortedPlans.filter((plan) => plan.duration_days === activeDuration);

  useEffect(() => {
    void loadPlans();
  }, [loadPlans]);

  const choosePlan = (plan: SubscriptionPlan) => {
    setSelectedPlan(plan);
    setPurchaseAttemptKey(crypto.randomUUID());
    dialog.onOpen();
  };

  const closeDialog = () => {
    if (purchasingPlanId !== null) return;
    dialog.onClose();
    setSelectedPlan(null);
    setPurchaseAttemptKey(null);
  };

  const buy = async () => {
    if (!selectedPlan || !purchaseAttemptKey) return;
    setPurchasingPlanId(selectedPlan.id);
    try {
      const result = await portalFetch<PortalPurchaseResult>(
        "/portal/purchase",
        {
          method: "POST",
          headers: { "Idempotency-Key": purchaseAttemptKey },
          body: { plan_id: selectedPlan.id },
        }
      );
      applyPurchase(result);
      dialog.onClose();
      setSelectedPlan(null);
      setPurchaseAttemptKey(null);
      toast({
        title: t("portal.purchaseSuccess"),
        status: "success",
        position: "top",
      });
      await loadPlans();
    } catch (error: any) {
      const detail = error?.data?.detail || error?.response?._data?.detail;
      toast({
        title: t(
          detail === "Insufficient wallet balance"
            ? "portal.insufficientBalance"
            : "portal.requestFailed"
        ),
        status: "error",
        position: "top",
      });
    } finally {
      setPurchasingPlanId(null);
    }
  };

  return (
    <VStack align="stretch" spacing="5">
      <Flex align="center" wrap="wrap" gap="3">
        {durations.length > 1 && (
          <Flex
            role="group"
            aria-label={t("portal.durationFilter")}
            wrap="wrap"
            gap="2"
          >
            {[null, ...durations].map((duration) => {
              const selected = duration === activeDuration;
              return (
                <Button
                  key={duration ?? "all"}
                  variant="ghost"
                  bg={selected ? "surface.active" : "portal.surface"}
                  color={selected ? "portal.accent" : "fg.muted"}
                  borderWidth="1px"
                  borderColor={selected ? "transparent" : "border.subtle"}
                  _hover={{ bg: "surface.hover" }}
                  aria-pressed={selected}
                  size="sm"
                  minH="11"
                  onClick={() => setSelectedDuration(duration)}
                >
                  {duration === null
                    ? t("portal.allDurations")
                    : t("portal.durationInDays", { count: duration })}
                </Button>
              );
            })}
          </Flex>
        )}
        <HStack
          as={Link}
          to="/portal/wallet"
          ms="auto"
          minH="11"
          px="3"
          py="2"
          bg="portal.surface"
          rounded="control"
          borderWidth="1px"
          borderColor="border.subtle"
          _hover={{ bg: "portal.inset" }}
        >
          <Text fontSize="sm" color="fg.muted">
            {t("portal.walletBalance")}
          </Text>
          <Text fontWeight="700" sx={{ fontVariantNumeric: "tabular-nums" }}>
            {money(me.wallet_balance_minor)}
          </Text>
        </HStack>
      </Flex>

      {plansError && (
        <Alert status="error" rounded="2xl" alignItems="center">
          <AlertIcon />
          <AlertDescription flex="1">
            {t("portal.dataLoadError")}
          </AlertDescription>
          <Button
            size="sm"
            variant="outline"
            colorScheme="red"
            onClick={loadPlans}
          >
            {t("portal.retry")}
          </Button>
        </Alert>
      )}

      <BootReady ready={!plansLoading} />
      {plansLoading && !sortedPlans.length ? (
        <VStack py="20">
          <Spinner color="primary.500" />
        </VStack>
      ) : plansError && !sortedPlans.length ? null : !sortedPlans.length ? (
        <Box layerStyle="portalPanel" p="8" textAlign="center">
          <Text color="fg.muted">{t("portal.noAuthorizedPlan")}</Text>
        </Box>
      ) : (
        <Grid
          templateColumns={{
            base: "minmax(0, 1fr)",
            md: "repeat(2, minmax(0, 1fr))",
            xl: "repeat(3, minmax(0, 1fr))",
          }}
          gap="5"
          alignItems="stretch"
        >
          {visiblePlans.map((plan) => {
            const isCurrent = me.subscription?.plan_id === plan.id;
            return (
              <Flex
                as="article"
                key={plan.id}
                layerStyle="portalPanel"
                borderColor={isCurrent ? "portal.accent" : "border.subtle"}
                direction="column"
                minW="0"
                p={{ base: 5, md: 6 }}
                gap="4"
              >
                <Flex justify="space-between" align="start" gap="2" wrap="wrap">
                  <Heading as="h2" size="md" overflowWrap="anywhere" minW="0">
                    {plan.name}
                  </Heading>
                  {isCurrent && (
                    <Badge
                      bg="surface.active"
                      color="portal.accent"
                      rounded="full"
                      px="2"
                    >
                      {t("portal.currentPlan")}
                    </Badge>
                  )}
                </Flex>
                <Text
                  fontSize={{ base: "3xl", md: "4xl" }}
                  lineHeight="1.1"
                  fontWeight="800"
                  sx={{ fontVariantNumeric: "tabular-nums" }}
                  letterSpacing="-.04em"
                  overflowWrap="anywhere"
                >
                  {money(plan.price_minor)}
                </Text>
                <Grid
                  as="dl"
                  templateColumns="repeat(2, minmax(0, 1fr))"
                  gap="3"
                  bg="portal.inset"
                  rounded="control"
                  p="3"
                >
                  <Box>
                    <Text as="dt" color="fg.muted" fontSize="sm">
                      {t("portal.planAllowance")}
                    </Text>
                    <Text as="dd" fontWeight="700" overflowWrap="anywhere">
                      {plan.data_limit
                        ? formatBytes(plan.data_limit)
                        : t("portal.unlimited")}
                    </Text>
                  </Box>
                  <Box>
                    <Text as="dt" color="fg.muted" fontSize="sm">
                      {t("portal.planDuration")}
                    </Text>
                    <Text as="dd" fontWeight="700" overflowWrap="anywhere">
                      {t("portal.durationInDays", { count: plan.duration_days })}
                    </Text>
                  </Box>
                </Grid>
                {plan.description && (
                  <Text
                    color="fg.muted"
                    whiteSpace="pre-line"
                    overflowWrap="anywhere"
                  >
                    {plan.description}
                  </Text>
                )}
                <Box mt="auto" pt="1">
                  <Button
                    colorScheme="primary"
                    w="full"
                    minH="11"
                    onClick={() => choosePlan(plan)}
                    isLoading={purchasingPlanId === plan.id}
                  >
                    {isCurrent ? t("portal.purchaseAgain") : t("portal.buyNow")}
                  </Button>
                </Box>
              </Flex>
            );
          })}
        </Grid>
      )}

      <AlertDialog
        isOpen={dialog.isOpen}
        leastDestructiveRef={cancelRef}
        onClose={closeDialog}
        isCentered
        closeOnEsc={purchasingPlanId === null}
        closeOnOverlayClick={purchasingPlanId === null}
      >
        <AlertDialogOverlay backdropFilter="var(--marzban-overlay-filter)">
          <AlertDialogContent layerStyle="portalPanel" mx="4">
            <AlertDialogHeader>
              {t("portal.confirmPurchaseTitle")}
            </AlertDialogHeader>
            <AlertDialogBody>
              <Text overflowWrap="anywhere">
                {t("portal.confirmPurchaseDescription", {
                  plan: selectedPlan?.name,
                  price: selectedPlan ? money(selectedPlan.price_minor) : "",
                })}
              </Text>
              {(me.subscription || me.user_id != null) && (
                <Alert mt="4" status="warning" rounded="control">
                  <AlertIcon />
                  <AlertDescription>
                    {t("portal.purchaseOverwriteWarning")}
                  </AlertDescription>
                </Alert>
              )}
            </AlertDialogBody>
            <AlertDialogFooter gap="3">
              <Button
                ref={cancelRef}
                variant="ghost"
                onClick={closeDialog}
                isDisabled={purchasingPlanId !== null}
              >
                {t("cancel")}
              </Button>
              <Button
                colorScheme="primary"
                onClick={buy}
                isLoading={purchasingPlanId !== null}
              >
                {t("portal.confirmPurchase")}
              </Button>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialogOverlay>
      </AlertDialog>
    </VStack>
  );
};
