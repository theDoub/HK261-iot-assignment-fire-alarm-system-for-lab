/**
 * screens/AlertHistory/AlertHistoryScreen.tsx
 * Mockup: alert-history-page.png
 * Status-transition audit trail for one alert.
 * API: GET /alerts/:id/histories (no global history endpoint exists in be/).
 */
import React from 'react';
import { View, Text, FlatList, StyleSheet, ActivityIndicator, TouchableOpacity } from 'react-native';
import { useRoute, useNavigation, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useAlertHistory } from '@/hooks/useAlertHistory';
import type { AlertHistoryEntry } from '@/types/alert';
import type { AlertsStackParamList, RootStackParamList } from '@/types/navigation';

type Route = RouteProp<AlertsStackParamList, 'AlertsHistory'>;

export function AlertHistoryScreen() {
  const { params } = useRoute<Route>();
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const { entries, isLoading, error, refetch } = useAlertHistory(params?.alertId);

  const renderEntry = ({ item }: { item: AlertHistoryEntry }) => (
    <TouchableOpacity
      style={styles.row}
      activeOpacity={0.8}
      onPress={() => navigation.navigate('AlertHistoryDetail', { entry: item })}
    >
      <View style={[styles.dot, { backgroundColor: item.severity === 'HIGH' ? '#e94560' : item.severity === 'MEDIUM' ? '#ffc107' : '#4caf50' }]} />
      <View style={styles.rowContent}>
        <Text style={styles.deviceName}>{item.deviceName || item.alertId}</Text>
        <Text style={styles.event}>{item.eventType}</Text>
        <Text style={styles.time}>{new Date(item.createdAt).toLocaleString()}</Text>
      </View>
    </TouchableOpacity>
  );

  return (
    <View style={styles.container}>
      <Text style={styles.header}>Alert History</Text>
      {isLoading && entries.length === 0 ? (
        <ActivityIndicator color="#e94560" />
      ) : error ? (
        <TouchableOpacity onPress={refetch}>
          <Text style={styles.error}>{error} — tap to retry</Text>
        </TouchableOpacity>
      ) : (
        <FlatList
          data={entries}
          keyExtractor={(e) => e.id}
          renderItem={renderEntry}
          ListEmptyComponent={<Text style={styles.empty}>No status changes recorded for this alert.</Text>}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f0f1a', padding: 16 },
  header: { color: '#fff', fontSize: 20, fontWeight: '700', marginBottom: 16 },
  row: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#1a1a2e', borderRadius: 10, padding: 12, marginBottom: 8 },
  dot: { width: 10, height: 10, borderRadius: 5, marginRight: 12 },
  rowContent: { flex: 1 },
  deviceName: { color: '#fff', fontWeight: '600', fontSize: 14 },
  event: { color: '#aaa', fontSize: 12 },
  time: { color: '#555', fontSize: 11 },
  empty: { color: '#888', fontSize: 13 },
  error: { color: '#e94560', fontSize: 13 },
});
