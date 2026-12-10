import {
  Box,
  Button,
  chakra,
  Drawer,
  DrawerBody,
  DrawerCloseButton,
  DrawerContent,
  DrawerOverlay,
  Flex,
  HStack,
  IconButton,
  Text,
  useColorMode,
  useDisclosure,
  useToast,
  VStack,
} from "@chakra-ui/react";
import {
  ArrowLeftOnRectangleIcon,
  Bars3Icon,
  HomeIcon,
  KeyIcon,
  LinkIcon,
  GlobeAltIcon,
  MoonIcon,
  ShoppingBagIcon,
  SunIcon,
  WalletIcon,
} from "@heroicons/react/24/outline";
import { Footer } from "components/Footer";
import { LogoIcon } from "components/AuthShell";
import { Language } from "components/Language";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  NavLink,
  Outlet,
  useLoaderData,
  useLocation,
  useNavigate,
  useOutletContext,
} from "react-router-dom";
import { portalFetch } from "service/http";
import {
  PortalAccount,
  PortalPurchaseResult,
  SubscriptionPlan,
  WalletTransaction,
} from "types/Commerce";
import { removePortalAuthToken } from "utils/portalAuthStorage";
import { updateThemeColor } from "utils/themeColor";

const iconStyle = { baseStyle: { w: 5, h: 5 } };
const OverviewIcon = chakra(HomeIcon, iconStyle);
const PlansIcon = chakra(ShoppingBagIcon, iconStyle);
const AccessIcon = chakra(LinkIcon, iconStyle);
const ExternalIcon = chakra(GlobeAltIcon, iconStyle);
const WalletNavIcon = chakra(WalletIcon, iconStyle);
const AccountSecurityIcon = chakra(KeyIcon, iconStyle);
const LogoutIcon = chakra(ArrowLeftOnRectangleIcon, iconStyle);
const MenuIcon = chakra(Bars3Icon, iconStyle);
const DarkIcon = chakra(MoonIcon, iconStyle);
const LightIcon = chakra(SunIcon, iconStyle);
const sidebarWidth = "232px";
const portalMaxWidth = "1280px";
const contentPadding = { base: 4, md: 8 };

type PortalContext = {
  me: PortalAccount;
  plans: SubscriptionPlan[];
  transactions: WalletTransaction[];
  plansError: boolean;
  transactionsError: boolean;
  plansLoading: boolean;
  transactionsLoading: boolean;
  applyPurchase: (result: PortalPurchaseResult) => void;
  loadPlans: () => Promise<void>;
  loadTransactions: () => Promise<void>;
};

export const usePortalContext = () => useOutletContext<PortalContext>();

const navigation = [
  { to: "/portal", key: "portal.navOverview", icon: OverviewIcon, end: true },
  { to: "/portal/plans", key: "portal.navPlans", icon: PlansIcon },
  { to: "/portal/access", key: "portal.navAccess", icon: AccessIcon },
  { to: "/portal/external-subscriptions", key: "commerce.privateExternalTitle", icon: ExternalIcon },
  { to: "/portal/wallet", key: "portal.navWallet", icon: WalletNavIcon },
  {
    to: "/portal/account",
    key: "portal.navAccountSecurity",
    icon: AccountSecurityIcon,
  },
];

const pageTitles: Record<string, string> = {
  "/portal": "portal.overviewTitle",
  "/portal/plans": "portal.storeTitle",
  "/portal/access": "portal.accessTitle",
  "/portal/external-subscriptions": "commerce.privateExternalTitle",
  "/portal/wallet": "portal.walletTitle",
  "/portal/account": "portal.accountSecurityTitle",
};

const PortalNavigation = ({ onNavigate }: { onNavigate?: () => void }) => {
  const { t } = useTranslation();
  return (
    <VStack
      as="nav"
      spacing="1"
      align="stretch"
      aria-label={t("portal.primaryNavigation")}
    >
      {navigation.map(({ to, key, icon: Icon, end }) => (
        <Button
          key={to}
          as={NavLink}
          to={to}
          end={end}
          justifyContent="flex-start"
          minH="11"
          h="auto"
          px="3"
          py="2"
          whiteSpace="normal"
          textAlign="start"
          leftIcon={<Icon />}
          variant="ghost"
          color="fg.muted"
          _hover={{ bg: "portal.inset", color: "fg.default" }}
          _activeLink={{
            bg: "surface.active",
            color: "portal.accent",
          }}
          onClick={onNavigate}
        >
          <Text as="span" overflowWrap="anywhere">
            {t(key)}
          </Text>
        </Button>
      ))}
    </VStack>
  );
};

export const PortalLayout = () => {
  const initialAccount = useLoaderData() as PortalAccount;
  const { t, i18n } = useTranslation();
  const location = useLocation();
  const navigate = useNavigate();
  const toast = useToast();
  const mobileNav = useDisclosure();
  const { colorMode, toggleColorMode } = useColorMode();
  const [me, setMe] = useState(initialAccount);
  const [plans, setPlans] = useState<SubscriptionPlan[]>([]);
  const [transactions, setTransactions] = useState<WalletTransaction[]>([]);
  const [plansError, setPlansError] = useState(false);
  const [transactionsError, setTransactionsError] = useState(false);
  const [plansLoading, setPlansLoading] = useState(true);
  const [transactionsLoading, setTransactionsLoading] = useState(true);

  const loadPlans = useCallback(async () => {
    setPlansLoading(true);
    setPlansError(false);
    try {
      setPlans(
        await portalFetch<SubscriptionPlan[]>("/portal/plans", {
          timeout: 15000,
        })
      );
    } catch (error) {
      setPlansError(true);
      toast({
        title: t("portal.requestFailed"),
        status: "error",
        position: "top",
      });
    } finally {
      setPlansLoading(false);
    }
  }, [t, toast]);

  const loadTransactions = useCallback(async () => {
    setTransactionsLoading(true);
    setTransactionsError(false);
    try {
      setTransactions(
        await portalFetch<WalletTransaction[]>(
          "/portal/wallet/transactions",
          { timeout: 15000 }
        )
      );
    } catch (error) {
      setTransactionsError(true);
      toast({
        title: t("portal.requestFailed"),
        status: "error",
        position: "top",
      });
    } finally {
      setTransactionsLoading(false);
    }
  }, [t, toast]);

  const logout = () => {
    removePortalAuthToken();
    navigate("/login");
  };

  const switchTheme = () => {
    updateThemeColor(colorMode === "dark" ? "light" : "dark");
    toggleColorMode();
  };

  const applyPurchase = useCallback((result: PortalPurchaseResult) => {
    setMe((account) => ({
      ...account,
      wallet_balance_minor: result.wallet_balance_minor,
      subscription: result.subscription,
      usage: result.usage,
    }));
  }, []);

  const pathname = location.pathname.replace(/\/$/, "");
  const title = t(pageTitles[pathname] || "portal.dashboardTitle");
  const context = useMemo(
    () => ({
      me,
      plans,
      transactions,
      plansError,
      transactionsError,
      plansLoading,
      transactionsLoading,
      applyPurchase,
      loadPlans,
      loadTransactions,
    }),
    [
      me,
      plans,
      transactions,
      plansError,
      transactionsError,
      plansLoading,
      transactionsLoading,
      applyPurchase,
      loadPlans,
      loadTransactions,
    ]
  );

  const sidebar = (
    <VStack minH="full" align="stretch" spacing="6">
      <HStack px="2" spacing="2" minH="10">
        <Box transform="scale(.72)" w="10" h="10" flexShrink={0}>
          <LogoIcon />
        </Box>
        <Text fontWeight="700" overflowWrap="anywhere">
          {t("portal.portalName")}
        </Text>
      </HStack>
      <PortalNavigation onNavigate={mobileNav.onClose} />
      <VStack
        mt="auto"
        pt="4"
        align="stretch"
        spacing="2"
        borderTopWidth="1px"
        borderColor="border.subtle"
      >
        <Text px="3" fontSize="sm" fontWeight="600" overflowWrap="anywhere">
          {me.username}
        </Text>
        <Button
          variant="ghost"
          justifyContent="flex-start"
          minH="11"
          px="3"
          leftIcon={<LogoutIcon />}
          color="fg.muted"
          onClick={logout}
        >
          {t("header.logout")}
        </Button>
      </VStack>
    </VStack>
  );

  return (
    <Flex minH="100vh" bg="portal.canvas">
      <Box
        as="aside"
        display={{ base: "none", lg: "block" }}
        position="fixed"
        insetInlineStart="0"
        top="0"
        w={sidebarWidth}
        h="100vh"
        p="5"
        zIndex="20"
        overflowY="auto"
        bg="portal.surface"
        borderInlineEndWidth="1px"
        borderColor="border.subtle"
      >
        {sidebar}
      </Box>

      <Drawer
        isOpen={mobileNav.isOpen}
        placement={i18n.dir() === "rtl" ? "right" : "left"}
        onClose={mobileNav.onClose}
      >
        <DrawerOverlay backdropFilter="var(--marzban-overlay-filter)" />
        <DrawerContent
          aria-label={t("portal.primaryNavigation")}
          bg="portal.surface"
          p="5"
        >
          <DrawerCloseButton
            aria-label={t("close")}
            top="5"
            minW="11"
            minH="11"
          />
          <DrawerBody p="0">{sidebar}</DrawerBody>
        </DrawerContent>
      </Drawer>

      <Box flex="1" minW="0" ms={{ base: 0, lg: sidebarWidth }}>
        <Box
          as="header"
          position="sticky"
          top="0"
          zIndex="10"
          bg="portal.canvas"
          borderBottomWidth="1px"
          borderColor="border.subtle"
        >
          <HStack
            minH={{ base: "64px", md: "76px" }}
            maxW={portalMaxWidth}
            mx="auto"
            px={contentPadding}
            justify="space-between"
          >
            <HStack spacing="2" minW="0">
              <IconButton
                display={{ base: "inline-flex", lg: "none" }}
                aria-label={t("portal.openNavigation")}
                icon={<MenuIcon />}
                minW="11"
                minH="11"
                variant="ghost"
                onClick={mobileNav.onOpen}
              />
              <Text
                as="h1"
                fontWeight="750"
                fontSize={{ base: "lg", md: "2xl" }}
                letterSpacing="-.025em"
                overflowWrap="anywhere"
              >
                {title}
              </Text>
            </HStack>
            <HStack flexShrink={0} spacing="1">
              <Language />
              <IconButton
                aria-label={t("portal.switchTheme")}
                icon={colorMode === "light" ? <DarkIcon /> : <LightIcon />}
                minW="11"
                minH="11"
                variant="ghost"
                onClick={switchTheme}
              />
            </HStack>
          </HStack>
        </Box>

        <Box
          as="main"
          maxW={portalMaxWidth}
          mx="auto"
          px={contentPadding}
          pt={{ base: 5, md: 8 }}
          pb="8"
        >
          <Outlet context={context} />
          <Footer mt="10" />
        </Box>
      </Box>
    </Flex>
  );
};
